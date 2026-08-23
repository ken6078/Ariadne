#!/usr/bin/env python
"""診斷 gadael 請假表單為何送不出去。

逐步複製 strategies/testing.py 的 GadaelRecipe，但在每一步 dump：
  - 所有發出的 REST 請求（method + url + status）
  - Angular 表單的 $valid / $invalid / $error
  - 各按鈕的 disabled / ng-disabled 狀態
  - 畫面上可見的錯誤訊息與目前 wizard 步驟

前置：容器已啟動且兩支 bootstrap 已跑過。

    python scripts/diagnose_gadael_absence.py [--headed]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = os.environ.get("GADAEL_BASE_URL", "http://localhost:3201").rstrip("/")
USER = os.environ.get("GADAEL_BOOTSTRAP_USER", "seed.user@example.invalid")
PASSWORD = os.environ.get("GADAEL_BOOTSTRAP_USER_PASSWORD", "SeedPass123!")
SHOT_DIR = Path(__file__).resolve().parent.parent / "screenshot" / "gadael_absence_diag"

# 讀取 Angular 表單狀態。GadaelRecipe 完全沒有做這件事 —— 它只看按鈕點得下去。
PROBE = r"""() => {
  const out = {url: location.hash, forms: [], buttons: [], errors: [], tableButtons: 0};
  if (!window.angular) { out.angular = false; return out; }
  out.angular = true;
  document.querySelectorAll('form').forEach(f => {
    const sc = angular.element(f).scope();
    const name = f.getAttribute('name');
    let ctrl = null;
    if (sc && name && sc[name]) ctrl = sc[name];
    out.forms.push({
      name: name,
      valid: ctrl ? ctrl.$valid : null,
      invalid: ctrl ? ctrl.$invalid : null,
      dirty: ctrl ? ctrl.$dirty : null,
      error: ctrl && ctrl.$error ? Object.keys(ctrl.$error).filter(k => ctrl.$error[k]) : null,
    });
  });
  document.querySelectorAll('button').forEach(b => {
    if (!b.offsetParent) return;               // 只看可見的
    out.buttons.push({
      text: (b.innerText || '').trim().slice(0, 30),
      disabled: b.disabled,
      ngDisabled: b.getAttribute('ng-disabled'),
      cls: (b.className || '').slice(0, 60),
    });
  });
  document.querySelectorAll('.alert, .text-danger, .help-block, [ng-messages]').forEach(e => {
    const t = (e.innerText || '').trim();
    if (t && e.offsetParent) out.errors.push(t.slice(0, 120));
  });
  out.tableButtons = document.querySelectorAll('table tbody button').length;
  // 日期欄位目前的 model 值
  out.dates = {};
  ['#adbsenceBeginDate', '#adbsenceEndDate'].forEach(s => {
    const el = document.querySelector(s);
    if (!el) { out.dates[s] = 'ABSENT'; return; }
    const sc = angular.element(el).scope();
    const expr = el.getAttribute('ng-model');
    let v = null;
    try { v = sc && expr ? angular.element(el).controller('ngModel').$modelValue : null; } catch (e) {}
    out.dates[s] = {value: el.value, model: v ? String(v) : null, expr: expr};
  });
  return out;
}"""

SET_DATES = r"""() => {
  if (!window.angular) return 0;
  let $p;
  try { $p = angular.element(document).injector().get('$parse'); } catch (e) { return 0; }
  let b = new Date(Date.now() + 14 * 864e5);
  while (b.getDay() !== 1) { b = new Date(b.getTime() + 864e5); }
  b.setHours(9, 0, 0, 0);
  const e = new Date(b.getTime() + 2 * 864e5);
  e.setHours(17, 0, 0, 0);
  const specs = [['#adbsenceBeginDate', b], ['#adbsenceEndDate', e]];
  let n = 0;
  specs.forEach(function (s) {
    const el = document.querySelector(s[0]);
    if (!el) return;
    const expr = el.getAttribute('ng-model');
    const sc = angular.element(el).scope();
    if (!expr || !sc) return;
    sc.$apply(function () { $p(expr).assign(sc, s[1]); });
    n++;
  });
  return n;
}"""


def dump(page, label: str, shots: bool = True) -> dict:
    st = page.evaluate(PROBE)
    print(f"\n{'='*70}\n### {label}\n{'='*70}")
    print(f"  hash      : {st['url']}")
    print(f"  forms     : {json.dumps(st['forms'], ensure_ascii=False)}")
    print(f"  dates     : {json.dumps(st['dates'], ensure_ascii=False)}")
    print(f"  table btns: {st['tableButtons']}")
    print("  buttons   :")
    for b in st["buttons"][:12]:
        flag = " [DISABLED]" if b["disabled"] else ""
        ng = f"  ng-disabled={b['ngDisabled']}" if b["ngDisabled"] else ""
        print(f"      '{b['text']}'{flag}{ng}")
    if st["errors"]:
        print("  可見訊息  :")
        for e in st["errors"][:8]:
            print(f"      {e!r}")
    else:
        print("  可見訊息  : （無）")
    if shots:
        SHOT_DIR.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(SHOT_DIR / f"{label.replace(' ', '_')}.png"))
    return st


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--headed", action="store_true")
    args = ap.parse_args()

    posts: list[str] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=not args.headed)
        ctx = browser.new_context(viewport={"width": 1440, "height": 1000})
        page = ctx.new_page()

        page.on("request", lambda r: posts.append(f"{r.method} {r.url}")
                if r.method != "GET" and "/rest/" in r.url else None)
        page.on("response", lambda r: print(f"    [NET] {r.request.method} {r.url.replace(BASE,'')} -> {r.status}")
                if r.request.method != "GET" and "/rest/" in r.url else None)
        page.on("console", lambda m: print(f"    [JS-{m.type}] {m.text[:120]}")
                if m.type in ("error", "warning") else None)

        print(f"[1] 以 seed 帳號登入 {USER}")
        page.goto(BASE, wait_until="domcontentloaded")
        r = page.evaluate(
            """async ([u,p]) => {
                const res = await fetch('/rest/anonymous/formlogin', {
                    method:'POST', headers:{'Content-Type':'application/json'},
                    body: JSON.stringify({username:u, password:p})});
                return [res.status, (await res.text()).slice(0,160)];
            }""", [USER, PASSWORD])
        print(f"    /rest/anonymous/formlogin -> {r[0]}  {r[1]}")
        if r[0] != 200:
            print("    !! 登入失敗，後續診斷無效")
            browser.close()
            return 1

        page.goto(f"{BASE}/#/account/requests/absence-edit", wait_until="domcontentloaded")
        page.wait_for_timeout(3000)
        dump(page, "A 進入表單")

        print("\n[2] 填時間欄位（複製 recipe）")
        for sel, val in (("#absenceBeginHour", "09:00"), ("#absenceEndHour", "17:00")):
            try:
                el = page.query_selector(sel)
                if el and el.is_visible():
                    page.fill(sel, val)
                    print(f"    填 {sel} = {val}")
            except Exception as exc:
                print(f"    填 {sel} 失敗: {exc}")

        print("\n[3] 用 ng-model 設日期（複製 recipe）")
        n = page.evaluate(SET_DATES)
        print(f"    設定了 {n} 個欄位")
        page.wait_for_timeout(1200)
        dump(page, "B 設完日期")

        print("\n[4] 點選額度列按鈕（複製 recipe）")
        clicked_row = False
        for btn in page.query_selector_all("table tbody button"):
            try:
                t = str(btn.inner_text() or "").strip()
                if not t or t.upper() in {"AM", "PM"}:
                    continue
                if btn.is_visible():
                    btn.click()
                    print(f"    點了額度按鈕 {t!r}")
                    clicked_row = True
                    break
            except Exception:
                continue
        if not clicked_row:
            print("    !! 沒有任何可點的額度按鈕")
        page.wait_for_timeout(1200)
        dump(page, "C 選完額度")

        print("\n[5] 點 Continue（複製 recipe）")
        for sel in ("button:has-text('Continue')", "button:has-text('Next')",
                    "button:has-text('Submit')", "button[type='submit']"):
            b = page.query_selector(sel)
            if b and b.is_visible():
                print(f"    點 {sel}  disabled={b.is_disabled()}")
                b.click()
                break
        else:
            print("    !! 找不到可見的 Continue")
        page.wait_for_timeout(1500)
        dump(page, "D 按完Continue")

        print("\n[6] 點 Save（複製 recipe）")
        for sel in ("button:has-text('Save')", "button:has-text('Confirm')"):
            b = page.query_selector(sel)
            if b and b.is_visible():
                print(f"    點 {sel}  disabled={b.is_disabled()}")
                b.click()
                break
        else:
            print("    !! 找不到可見的 Save")
        page.wait_for_timeout(2500)
        dump(page, "E 按完Save")

        print(f"\n{'='*70}\n### 結論\n{'='*70}")
        print(f"  非 GET 的 /rest/ 請求數: {len(posts)}")
        for p in posts:
            print(f"      {p.replace(BASE,'')}")
        if not posts:
            print("      → 請假單完全沒有送出（與 120 分鐘 run 的觀察一致）")
        print(f"  截圖: {SHOT_DIR}")
        browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
