#!/usr/bin/env python
"""決定性測試：用「真實點擊」操作 datepicker，看請假單能不能真的送出。

對照組是 GadaelRecipe 目前的做法（$parse().assign() 直接寫 ng-model），
它會讓 scope.periods 沒被建立，第二步拋 `_id` undefined、Save 永遠 disabled。

若真實點擊能讓 distribution.completed 變 true 並 POST 成功，
就證明這是 recipe 的驅動方式問題（我們可以修），而不是 gadael 本身壞掉。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = os.environ.get("GADAEL_BASE_URL", "http://localhost:3201").rstrip("/")
USER = os.environ.get("GADAEL_BOOTSTRAP_USER", "seed.user@example.invalid")
PASSWORD = os.environ.get("GADAEL_BOOTSTRAP_USER_PASSWORD", "SeedPass123!")
SHOT = Path(__file__).resolve().parent.parent / "screenshot" / "gadael_absence_diag"

STATE = r"""() => {
  const btn = Array.from(document.querySelectorAll('button')).find(b=>/save/i.test(b.innerText));
  const sc = btn ? angular.element(btn).scope() : null;
  const rows = Array.from(document.querySelectorAll('table tbody tr'))
      .map(r=>Array.from(r.children).map(c=>c.innerText.trim().slice(0,20)).join(' | '));
  return {
    hash: location.hash,
    saveDisabled: btn ? btn.disabled : null,
    completed: sc && sc.distribution ? sc.distribution.completed : null,
    periods: sc && sc.periods ? sc.periods.length : null,
    rows: rows.slice(0, 6),
    inputs: Array.from(document.querySelectorAll('input')).filter(e=>e.offsetParent)
             .map(e=>({id:e.id, m:e.getAttribute('ng-model'), v:String(e.value).slice(0,20)})),
  };
}"""


def main() -> int:
    posts = []
    with sync_playwright() as pw:
        br = pw.chromium.launch(headless=True)
        page = br.new_context(viewport={"width": 1500, "height": 1100}).new_page()
        page.on("response", lambda r: (
            posts.append(f"{r.request.method} {r.url.replace(BASE,'')} -> {r.status}"),
            print(f"  [NET] {r.request.method} {r.url.replace(BASE,'')} -> {r.status}"))
            if r.request.method != "GET" and "/rest/" in r.url else None)
        page.on("console", lambda m: print(f"  [JS-error] {m.text[:130]}")
                if m.type == "error" and "rect" not in m.text else None)

        page.goto(BASE, wait_until="domcontentloaded")
        page.evaluate("""async ([u,p]) => (await fetch('/rest/anonymous/formlogin',
            {method:'POST',headers:{'Content-Type':'application/json'},
             body:JSON.stringify({username:u,password:p})})).status""", [USER, PASSWORD])
        page.goto(f"{BASE}/#/account/requests/absence-edit", wait_until="domcontentloaded")
        page.wait_for_timeout(3000)

        # --- 真實點擊 datepicker ---------------------------------------
        # AngularStrap bs-datepicker：點輸入框開日曆，再點日期格。
        for sel, label in (("#adbsenceBeginDate", "起"), ("#adbsenceEndDate", "訖")):
            print(f"\n[點擊 {label}日期 {sel}]")
            page.click(sel)
            page.wait_for_timeout(900)
            # 下個月，確保是未來日期
            nxt = page.query_selector(".dropdown-menu button.next, .dropdown-menu [ng-click*='move(1)']")
            if nxt and nxt.is_visible():
                nxt.click(); page.wait_for_timeout(600)
            # 選一個可點（非 disabled、非 muted）的日期格
            picked = False
            for b in page.query_selector_all(".dropdown-menu table td button"):
                try:
                    if not b.is_visible() or b.is_disabled():
                        continue
                    cls = str(b.get_attribute("class") or "")
                    if "text-muted" in cls or "disabled" in cls:
                        continue
                    t = (b.inner_text() or "").strip()
                    if label == "訖" and t.isdigit() and int(t) < 10:
                        continue          # 訖日挑晚一點，確保晚於起日
                    b.click(); picked = True
                    print(f"    選了 {t!r}")
                    break
                except Exception:
                    continue
            if not picked:
                print("    !! 沒有可點的日期格")
            page.wait_for_timeout(900)

        s = page.evaluate(STATE)
        print(f"\n填完日期: inputs={[(i['id'], i['v']) for i in s['inputs'] if i['id']]}")

        print("\n[按 Continue]")
        btn = page.query_selector("button:has-text('Continue')")
        print(f"    Continue disabled={btn.is_disabled() if btn else 'N/A'}")
        if btn and not btn.is_disabled():
            btn.click()
        page.wait_for_timeout(3000)

        s = page.evaluate(STATE)
        print(f"\n===== 第二步狀態 =====")
        print(f"  distribution.completed : {s['completed']}")
        print(f"  scope.periods          : {s['periods']}")
        print(f"  Save disabled          : {s['saveDisabled']}")
        print(f"  表格資料列 ({len(s['rows'])}):")
        for r in s["rows"]:
            print(f"      {r}")
        print(f"  可見 input: {[(i['id'] or i['m'], i['v']) for i in s['inputs']][:8]}")
        SHOT.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(SHOT / "realclick_step2.png"), full_page=True)

        # 若有數量輸入框，填滿以完成 distribution
        if not s["completed"]:
            print("\n[嘗試填分配數量]")
            for inp in page.query_selector_all("table input"):
                try:
                    if inp.is_visible():
                        inp.fill("1")
                        print(f"    填了 {inp.get_attribute('ng-model')} = 1")
                except Exception:
                    continue
            page.wait_for_timeout(1500)
            s = page.evaluate(STATE)
            print(f"    -> completed={s['completed']} saveDisabled={s['saveDisabled']}")

        print("\n[按 Save]")
        sv = page.query_selector("button:has-text('Save')")
        if sv:
            print(f"    Save disabled={sv.is_disabled()}")
            if not sv.is_disabled():
                sv.click()
                page.wait_for_timeout(3000)
        print(f"\n最終 hash: {page.evaluate('location.hash')}")
        page.screenshot(path=str(SHOT / "realclick_final.png"), full_page=True)

        print(f"\n{'='*64}\n非 GET 的 /rest/ 請求:")
        for p in posts:
            print(f"   {p}")
        ok = any("request" in p.lower() and "login" not in p.lower() for p in posts)
        print(f"\n>>> 請假單有送出: {'是 ✅' if ok else '否 ❌'}")
        br.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
