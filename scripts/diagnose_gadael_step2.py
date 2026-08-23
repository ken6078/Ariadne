#!/usr/bin/env python
"""Dump gadael 請假 wizard 第二步（分配 distribution）的完整控制項。

第一支診斷證明：recipe 把 timepicker 的時／分按鈕誤認成請假額度列，
所以從未選到 right，第二步的 Save 會在 createDistribution 拋錯。
這支只做「填日期 → Continue」，然後把第二步的所有可互動元素列出來，
用來確認正確的填法。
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

SET_DATES = r"""() => {
  const $p = angular.element(document).injector().get('$parse');
  let b = new Date(Date.now() + 14 * 864e5);
  while (b.getDay() !== 1) { b = new Date(b.getTime() + 864e5); }
  b.setHours(9, 0, 0, 0);
  const e = new Date(b.getTime() + 2 * 864e5);
  e.setHours(17, 0, 0, 0);
  let n = 0;
  [['#adbsenceBeginDate', b], ['#adbsenceEndDate', e]].forEach(function (s) {
    const el = document.querySelector(s[0]);
    if (!el) return;
    const sc = angular.element(el).scope();
    sc.$apply(function () { $p(el.getAttribute('ng-model')).assign(sc, s[1]); });
    n++;
  });
  return n;
}"""

DUMP2 = r"""() => {
  const out = {inputs: [], buttons: [], tables: [], scope: null, texts: []};
  document.querySelectorAll('input, select, textarea').forEach(e => {
    if (!e.offsetParent) return;
    out.inputs.push({tag: e.tagName, id: e.id, name: e.name, type: e.type,
                     ngModel: e.getAttribute('ng-model'), value: String(e.value).slice(0,30)});
  });
  document.querySelectorAll('button').forEach(b => {
    if (!b.offsetParent) return;
    out.buttons.push({text:(b.innerText||'').trim().slice(0,28), ngClick:b.getAttribute('ng-click'),
                      ngDisabled:b.getAttribute('ng-disabled'), disabled:b.disabled});
  });
  document.querySelectorAll('table').forEach(t => {
    const head = Array.from(t.querySelectorAll('thead th')).map(x=>x.innerText.trim()).join(' | ');
    const rows = Array.from(t.querySelectorAll('tbody tr')).slice(0,4)
      .map(r => Array.from(r.children).map(c=>c.innerText.trim().slice(0,22)).join(' | '));
    out.tables.push({head: head, rows: rows});
  });
  // distribution 物件是 Save 的閘門
  const saveBtn = Array.from(document.querySelectorAll('button')).find(b=>/save/i.test(b.innerText));
  if (saveBtn) {
    const sc = angular.element(saveBtn).scope();
    try {
      out.scope = {
        distribution: sc.distribution ? {completed: sc.distribution.completed,
                                         keys: Object.keys(sc.distribution)} : 'undefined',
        hasRequest: !!sc.request,
        periods: sc.periods ? sc.periods.length : null,
      };
    } catch (e) { out.scope = 'err ' + e.message; }
  }
  document.querySelectorAll('h1,h2,h3,h4,legend,.panel-heading,label').forEach(e=>{
    const t=(e.innerText||'').trim(); if(t && e.offsetParent && t.length<60) out.texts.push(t);
  });
  return out;
}"""


def main() -> int:
    with sync_playwright() as pw:
        br = pw.chromium.launch(headless=True)
        page = br.new_context(viewport={"width": 1440, "height": 1100}).new_page()
        page.on("response", lambda r: print(f"  [NET] {r.request.method} {r.url.replace(BASE,'')} -> {r.status}")
                if "/rest/" in r.url else None)
        page.on("console", lambda m: print(f"  [JS-{m.type}] {m.text[:150]}") if m.type == "error" else None)

        page.goto(BASE, wait_until="domcontentloaded")
        st = page.evaluate("""async ([u,p]) => (await fetch('/rest/anonymous/formlogin',
            {method:'POST',headers:{'Content-Type':'application/json'},
             body:JSON.stringify({username:u,password:p})})).status""", [USER, PASSWORD])
        print(f"login -> {st}")

        page.goto(f"{BASE}/#/account/requests/absence-edit", wait_until="domcontentloaded")
        page.wait_for_timeout(3000)
        print(f"設日期 -> {page.evaluate(SET_DATES)} 個欄位")
        page.wait_for_timeout(1000)

        # 直接按 Continue，不碰 timepicker
        page.click("button:has-text('Continue')")
        page.wait_for_timeout(2500)

        d = page.evaluate(DUMP2)
        SHOT.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(SHOT / "step2_full.png"), full_page=True)

        print("\n===== wizard 第二步 =====")
        print(f"scope: {d['scope']}")
        print(f"\n標題/標籤: {d['texts'][:12]}")
        print(f"\n可見 input/select ({len(d['inputs'])}):")
        for i in d["inputs"][:15]:
            print(f"   {i['tag']:<8} id={i['id']!r:<24} type={i['type']!r:<10} ng-model={i['ngModel']!r} value={i['value']!r}")
        print(f"\n可見 button ({len(d['buttons'])}):")
        for b in d["buttons"][:12]:
            print(f"   {b['text']!r:<26} ng-click={b['ngClick']!r} ng-disabled={b['ngDisabled']!r} disabled={b['disabled']}")
        print(f"\n表格 ({len(d['tables'])}):")
        for t in d["tables"][:4]:
            print(f"   head: {t['head']}")
            for r in t["rows"]:
                print(f"     row: {r}")
        print(f"\n截圖: {SHOT/'step2_full.png'}")
        br.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
