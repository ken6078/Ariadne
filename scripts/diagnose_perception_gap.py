#!/usr/bin/env python3
"""Why do export controls never reach the agent's perception?

Across three AUTs the export endpoints stayed at 0-7% and the runs showed zero
export controls in perception output. The HTML budget was never tripped, so the
capture was not truncated — which leaves two possibilities, and they call for
different fixes:

    A. the control is absent from the DOM until a menu/tab is opened
    B. the control is in the DOM and perception drops it

This walks the real application and answers that, by comparing what the page
actually contains against what the agent's own extractors return for the very
same HTML.

    python scripts/diagnose_perception_gap.py --url http://localhost:3201 \
        --user vector@selab.com --password selab1623
"""
from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent_framework.page_perception import PagePerceptor          # noqa: E402
from agent_framework.semantic_viewport import SemanticResourceViewport  # noqa: E402

VERB = re.compile(r"export|download|generate|report|excel|csv|xls|pdf|backup", re.I)


def controls_in_dom(page):
    """Every clickable the browser can see, straight from the live DOM."""
    return page.evaluate(
        """() => Array.from(document.querySelectorAll(
               'a,button,input[type=button],input[type=submit],[role=button],[role=menuitem]'))
             .map(e => ({
                 tag: e.tagName.toLowerCase(),
                 text: (e.innerText || e.value || '').trim().slice(0, 60),
                 id: e.id || '', href: e.getAttribute('href') || '',
                 aria: e.getAttribute('aria-label') || '',
                 hidden: !(e.offsetWidth || e.offsetHeight || e.getClientRects().length),
             }))"""
    )


def describe(c):
    bits = [c["text"] or "(no text)"]
    if c["id"]:
        bits.append(f"#{c['id']}")
    if c["href"]:
        bits.append(c["href"][:40])
    return f"<{c['tag']}> " + "  ".join(bits) + ("   [HIDDEN]" if c["hidden"] else "")


def report(page, label):
    print(f"\n{'=' * 78}\n### {label}\n    {page.url}")
    dom = controls_in_dom(page)
    dom_hits = [c for c in dom if VERB.search(f"{c['text']} {c['id']} {c['href']} {c['aria']}")]
    print(f"  DOM 可點擊元素 {len(dom)} 個，其中匯出類 {len(dom_hits)} 個")
    for c in dom_hits[:12]:
        print("    " + describe(c))
    if dom_hits:
        hidden = sum(1 for c in dom_hits if c["hidden"])
        print(f"    -> 其中 {hidden} 個目前不可見（藏在選單/分頁裡）")

    html = page.content()
    state = {"url": page.url, "title": page.title(), "html": html}
    fields = PagePerceptor().perceive(state).form_fields
    f_hits = [f for f in fields
              if VERB.search(f"{f.name} {f.selector} {getattr(f, 'label', '')} {getattr(f, 'placeholder', '')}")]
    cands = SemanticResourceViewport().get_actionable_elements(html, required_resources=[])
    c_hits = [c for c in cands if VERB.search(str(c))]

    print(f"  感知 form_fields {len(fields)} 個，其中匯出類 {len(f_hits)} 個")
    for f in f_hits[:6]:
        print(f"    {f.selector}  type={f.field_type}  name={f.name!r}")
    print(f"  viewport 候選 {len(cands)} 個，其中匯出類 {len(c_hits)} 個")
    for c in c_hits[:6]:
        print("    " + str({k: v for k, v in c.items() if v})[:150])

    if dom_hits and not (f_hits or c_hits):
        print("  >>> 判定 B：控制項在 DOM 裡，但感知層把它丟了")
    elif not dom_hits:
        print("  >>> 判定 A：控制項根本不在 DOM 裡（要先開選單/分頁才會渲染）")
    else:
        print("  >>> 感知有看到；問題不在這一頁")
    return dom_hits


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:3201")
    ap.add_argument("--user", default="vector@selab.com")
    ap.add_argument("--password", default="selab1623")
    ap.add_argument("--paths", nargs="*", default=[
        "/#/admin/users", "/#/admin/exports", "/#/account/requests",
    ])
    args = ap.parse_args()

    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_context(accept_downloads=True).new_page()

        page.set_default_timeout(15000)
        page.goto(f"{args.url}/#/login", wait_until="domcontentloaded")
        page.wait_for_timeout(4000)          # the SPA renders after the document
        # The REST form-login the login profile already documents. Driving the
        # SPA's own form is flakier and is not what this diagnostic is testing.
        resp = page.request.post(f"{args.url}/rest/anonymous/formlogin",
                                 form={"username": args.user, "password": args.password})
        print(f"登入 {resp.status} ({'ok' if resp.ok else 'FAILED'})")
        page.goto(f"{args.url}/#/admin/users", wait_until="domcontentloaded")
        page.wait_for_timeout(3000)
        print(f"登入後 URL: {page.url}")

        for path in args.paths:
            try:
                page.goto(f"{args.url}{path}", wait_until="domcontentloaded")
                page.wait_for_timeout(3000)
                report(page, path)
            except Exception as exc:
                print(f"\n### {path}: 無法載入 ({exc})")

        # Menus are the prime suspect for verdict A: open every likely trigger on
        # the landing page and see whether export controls appear that were not
        # in the DOM a moment ago.
        page.goto(f"{args.url}/#/admin", wait_until="domcontentloaded")
        page.wait_for_timeout(1500)
        before = {describe(c) for c in controls_in_dom(page)}
        opened = 0
        for sel in ("[data-toggle='dropdown']", ".dropdown-toggle", "[aria-haspopup]",
                    "button.actions", "[role='button']"):
            for el in page.query_selector_all(sel)[:6]:
                try:
                    el.click(timeout=1500)
                    page.wait_for_timeout(400)
                    opened += 1
                except Exception:
                    pass
        after = controls_in_dom(page)
        new = [c for c in after if describe(c) not in before]
        new_exports = sum(1 for c in new
                          if VERB.search(f"{c['text']} {c['id']} {c['href']}"))
        print(f"\n{'=' * 78}\n### 展開 {opened} 個選單後")
        print(f"  新出現的可點擊元素 {len(new)} 個，其中匯出類 {new_exports} 個")
        for c in new[:12]:
            print("    " + describe(c))

        # The run never once logged the string "admin/exports" in 30 minutes,
        # not even as a link. So ask directly: from the pages the agent does
        # reach, is there any anchor that leads there?
        print(f"\n{'=' * 78}\n### 導覽可達性：從 agent 實際造訪的頁面出發")
        for path in ("/#/admin/users", "/#/admin/requests", "/#/home"):
            page.goto(f"{args.url}{path}", wait_until="domcontentloaded")
            page.wait_for_timeout(2500)
            hrefs = page.evaluate(
                "() => Array.from(document.querySelectorAll('a[href]'))"
                ".map(a => a.getAttribute('href'))")
            exp = [h for h in hrefs if h and "export" in h.lower()]
            print(f"  {path:<22} 連結 {len(hrefs):>3} 個，指向 export 的 {len(exp)} 個 {exp[:3]}")

        browser.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
