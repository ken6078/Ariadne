#!/usr/bin/env python3
"""Repeated login test — exercises FormSuccessDetector (P51) on Faveo.

Tests multiple login scenarios and logs the decision process:
1. Valid admin login (admin@faveo.com / password123) — should SUCCEED
2. Wrong password (admin@faveo.com / wrongpass) — should FAIL
3. Non-existent user (nobody@test.com / password123) — should FAIL
4. Valid agent login (agent@faveo.com / password123) — should SUCCEED
5. Empty fields — should FAIL

Outputs a JSON report with all judgment decisions for audit.
"""
import json
import os
import sys
import time

# Ensure aiguide_standalone is importable
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from playwright.sync_api import sync_playwright
from strategies.form_success_detector import FormSuccessDetector


FAVEO_URL = "http://localhost:3003/public/auth/login"

TEST_CASES = [
    {"name": "valid_admin",    "email": "admin@faveo.com",  "password": "password123",  "expect": True},
    {"name": "wrong_password", "email": "admin@faveo.com",  "password": "wrong_pass",   "expect": False},
    {"name": "no_such_user",   "email": "nobody@test.com",  "password": "password123",  "expect": False},
    {"name": "valid_agent",    "email": "agent@faveo.com",  "password": "password123",  "expect": True},
    {"name": "empty_email",    "email": "",                  "password": "password123",  "expect": False},
    {"name": "empty_password", "email": "admin@faveo.com",  "password": "",             "expect": False},
]


def run_login_test(page, detector: FormSuccessDetector, tc: dict) -> dict:
    """Run a single login test case and return results."""
    name = tc["name"]
    print(f"\n{'='*60}")
    print(f"Test: {name} (email={tc['email']!r}, expect={'SUCCESS' if tc['expect'] else 'FAIL'})")
    print(f"{'='*60}")

    # Navigate to login page
    page.goto(FAVEO_URL, wait_until="networkidle", timeout=15000)
    time.sleep(1)

    # Verify login form is present
    email_input = page.query_selector("input[name='email'], input[type='email']")
    pass_input = page.query_selector("input[type='password']")
    # Find the submit button within the LOGIN form (not the search form)
    submit_btn = None
    if pass_input:
        try:
            submit_btn_handle = pass_input.evaluate_handle(
                'el => { const f = el.closest("form"); '
                'return f ? f.querySelector("button[type=submit]") : null; }'
            )
            submit_btn = submit_btn_handle.as_element() if submit_btn_handle else None
        except Exception:
            pass
    if not submit_btn:
        # Fallback: button with text Login
        submit_btn = page.query_selector("button:has-text('Login')")
    if not email_input or not pass_input or not submit_btn:
        print(f"  [SKIP] Login form not found on {FAVEO_URL}")
        return {"name": name, "skipped": True, "reason": "form not found"}

    # P51: Capture pre-submit
    pre_snapshot = detector.capture_pre_submit(page)
    print(f"  Pre-submit URL: {pre_snapshot['url']}")
    print(f"  Pre-submit vector keys: {len(pre_snapshot['vector'])}")

    # Fill fields
    try:
        email_input.fill(tc["email"])
        pass_input.fill(tc["password"])
    except Exception as e:
        print(f"  [ERROR] Fill failed: {e}")
        return {"name": name, "error": str(e)}

    # Submit
    try:
        submit_btn.click()
        time.sleep(2)
        page.wait_for_load_state("networkidle", timeout=8000)
    except Exception:
        time.sleep(2)

    # P51: Judge post-submit (with session probe for Faveo's non-redirect login)
    judgment = detector.judge_post_submit(
        page, pre_snapshot, form_type="login",
        session_probe_url="http://localhost:3003/public/dashboard"
    )

    # Print decision process
    print(f"  Post-submit URL: {judgment.url_after or page.url}")
    print(f"  Similarity score: {judgment.similarity_score:.4f}")
    print(f"  Decision method: {judgment.decision_method}")
    print(f"  Success: {judgment.success}")
    if judgment.llm_reasoning:
        print(f"  LLM reasoning: {judgment.llm_reasoning[:200]}")
    if judgment.error_messages:
        print(f"  Errors: {judgment.error_messages}")
    if judgment.diff_summary:
        # Show first 3 diff lines
        lines = [l for l in judgment.diff_summary.split("\n")
                 if l.startswith("+") or l.startswith("-")]
        for l in lines[:5]:
            print(f"  diff: {l[:100]}")

    # Check against expected
    match = judgment.success == tc["expect"]
    if match:
        print(f"  -> CORRECT (expected={'SUCCESS' if tc['expect'] else 'FAIL'}, got={'SUCCESS' if judgment.success else 'FAIL'})")
    else:
        print(f"  -> MISMATCH! (expected={'SUCCESS' if tc['expect'] else 'FAIL'}, got={'SUCCESS' if judgment.success else 'FAIL'})")

    # Logout if login succeeded (so next test starts fresh)
    if judgment.success:
        try:
            page.goto("http://localhost:3003/public/auth/logout",
                       wait_until="networkidle", timeout=10000)
            time.sleep(1)
        except Exception:
            # Force clear cookies
            page.context.clear_cookies()
            time.sleep(0.5)

    return {
        "name": name,
        "expected": tc["expect"],
        "actual_success": judgment.success,
        "correct": match,
        "similarity": judgment.similarity_score,
        "method": judgment.decision_method,
        "llm_reasoning": judgment.llm_reasoning,
        "errors": judgment.error_messages,
        "url_before": judgment.url_before,
        "url_after": judgment.url_after,
    }


def main():
    detector = FormSuccessDetector(similarity_threshold=0.92)
    results = []

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context()
        page = context.new_page()

        for tc in TEST_CASES:
            try:
                r = run_login_test(page, detector, tc)
                results.append(r)
            except Exception as e:
                print(f"  [EXCEPTION] {e}")
                results.append({"name": tc["name"], "error": str(e)})
                # Reset page state
                page.context.clear_cookies()

        browser.close()

    # Summary
    print(f"\n{'='*60}")
    print("SUMMARY")
    print(f"{'='*60}")
    correct = sum(1 for r in results if r.get("correct"))
    total = len(results)
    print(f"Correct: {correct}/{total}")
    for r in results:
        icon = "✓" if r.get("correct") else "✗"
        status = "SKIP" if r.get("skipped") else ("ERR" if r.get("error") else f"sim={r.get('similarity', 0):.3f}")
        print(f"  {icon} {r['name']}: {status} | method={r.get('method', 'N/A')}")

    # Save report
    report_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "results", "p51_login_test_report.json")
    os.makedirs(os.path.dirname(report_path), exist_ok=True)
    with open(report_path, "w") as f:
        json.dump({
            "test_results": results,
            "judgment_history": detector.get_history(),
            "summary": {"correct": correct, "total": total},
        }, f, indent=2, ensure_ascii=False)
    print(f"\nReport saved to: {report_path}")

    # Also save judgment history separately
    detector.save_history(os.path.join(os.path.dirname(report_path),
                                       "p51_judgment_history.json"))

    return 0 if correct == total else 1


if __name__ == "__main__":
    sys.exit(main())
