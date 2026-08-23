#!/usr/bin/env python3
"""Causal check: does the rotation actually press agilefant's export button?

The unit tests prove the picker rotates over a fake DOM. They cannot prove the
thing that mattered — that on the real page the export button is among the
buttons collected, and that pressing it produces a file. Three rounds of the
campaign perceived `#generateTree_generateExcel` 31, 39 and 54 times and clicked
it zero times, so "the code is right" is exactly the claim that needs evidence.

Run with agilefant up on :3204.
"""
from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from playwright.sync_api import sync_playwright  # noqa: E402

from strategies.form_ops import (  # noqa: E402
    _describe_action_button,
    _form_action_buttons,
    _pick_rotating_form_action,
)

BASE = "http://localhost:3204/agilefant"


class Ctx:
    """Just the attribute the picker stores its counter on."""


def main() -> int:
    downloads: list[str] = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        context = browser.new_context(accept_downloads=True)
        page = context.new_page()
        page.on("download", lambda d: downloads.append(d.suggested_filename))

        page.goto(f"{BASE}/login.jsp", wait_until="domcontentloaded")
        page.fill("input[name='j_username']", "admin")
        page.fill("input[name='j_password']", "secret")
        page.click("input[type='submit']")
        page.wait_for_load_state("networkidle")
        print(f"logged in -> {page.url}")

        page.goto(f"{BASE}/timesheet.action", wait_until="networkidle")
        print(f"timesheet -> {page.url}")

        forms = page.query_selector_all("form")
        print(f"forms on page: {len(forms)}")

        target = None
        for i, form in enumerate(forms):
            buttons = _form_action_buttons(form)
            labels = [_describe_action_button(b) for b in buttons]
            if labels:
                print(f"  form[{i}] actions collected: {labels}")
            if any("Excel" in l or "excel" in l for l in labels):
                target = form
        if target is None:
            print("\nFAIL: no form exposes the export button to the collector")
            print("      (the rotation cannot press what it never collects)")
            return 1

        ctx = Ctx()
        pressed = []
        for visit in range(4):
            # Re-acquire the form every visit. Clicking re-renders the page and
            # detaches the old handle; the agent re-derives it from the last
            # filled field on each submit, so holding one across visits would be
            # testing something the agent never does.
            page.goto(f"{BASE}/timesheet.action", wait_until="networkidle")
            form = next((f for f in page.query_selector_all("form")
                         if any("xcel" in _describe_action_button(b)
                                for b in _form_action_buttons(f))), None)
            if form is None:
                print(f"  visit {visit + 1}: form not found")
                break
            btn, label, idx, total = _pick_rotating_form_action(ctx, form, "/timesheet.action")
            if not btn:
                print(f"  visit {visit + 1}: no action collected")
                break
            pressed.append(label)
            print(f"  visit {visit + 1}: action {idx + 1}/{total} -> {label}")
            try:
                btn.click()
                page.wait_for_timeout(2500)
            except Exception as exc:
                print(f"    (click raised: {exc})")

        print(f"\npressed across 4 visits: {pressed}")
        print(f"downloads observed: {downloads}")

        reached = any("xcel" in p for p in pressed)
        print(f"\n{'PASS' if reached else 'FAIL'}: export button "
              f"{'was' if reached else 'was NOT'} reached by rotation")
        if reached and not downloads:
            print("NOTE: reached but no download fired — the click may need the "
                  "report generated first; the coverage effect still needs checking")
        browser.close()
    return 0 if reached else 1


if __name__ == "__main__":
    sys.exit(main())
