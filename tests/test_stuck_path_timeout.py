"""Tests for the stuck-path timeout + analysis feature.

Verifies:
1. _check_step_budget raises StepTimeBudgetExceeded after budget expires
2. StuckPathAnalyzer collects records and generates Markdown + JSON report
3. _budget_check wrappers in testing.py and form_ops.py import correctly
"""
import os
import sys
import json
import time
import tempfile

# Ensure project root is on path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

# ---------------------------------------------------------------------------
# Test 1: StepTimeBudgetExceeded is raised correctly
# ---------------------------------------------------------------------------
def test_step_budget_exceeded():
    from main import _check_step_budget, StepTimeBudgetExceeded, _STEP_TIME_BUDGET

    # Create a minimal mock context with the required attributes
    class MockCtx:
        _step_start_time = 0.0
        _step_pause_start = 0.0
        _step_pause_accumulated = 0.0
        _current_step = 5

    ctx = MockCtx()

    # Budget not started (start_time=0) → should NOT raise
    ctx._step_start_time = 0.0
    _check_step_budget(ctx, "test_no_raise")
    print("[PASS] No raise when _step_start_time == 0")

    # Budget recently started → should NOT raise
    ctx._step_start_time = time.time()
    _check_step_budget(ctx, "test_fresh")
    print("[PASS] No raise when budget just started")

    # Budget expired → SHOULD raise
    ctx._step_start_time = time.time() - (_STEP_TIME_BUDGET + 1)
    raised = False
    try:
        _check_step_budget(ctx, "test_expired")
    except StepTimeBudgetExceeded as e:
        raised = True
        assert "exceeded" in str(e).lower(), f"Unexpected message: {e}"
        assert str(ctx._current_step) in str(e), f"Step number not in message: {e}"
    assert raised, "StepTimeBudgetExceeded was NOT raised when budget expired"
    print(f"[PASS] StepTimeBudgetExceeded raised after {_STEP_TIME_BUDGET}s budget")


# ---------------------------------------------------------------------------
# Test 2: StuckPathAnalyzer record + report generation (no LLM)
# ---------------------------------------------------------------------------
def test_stuck_analyzer_report():
    from core.stuck_path_analyzer import StuckPathAnalyzer, StuckRecord

    analyzer = StuckPathAnalyzer()

    # Add some test records
    analyzer.record(StuckRecord(
        step=10,
        url="http://localhost:3000/settings/authentication/",
        page_title="Authentication Settings",
        trigger="TIMEOUT",
        elapsed_s=12.5,
        recent_actions=["fill EMAIL", "fill PASSWORD", "click SUBMIT"],
        form_fields=["#email", "#password", "#ldap-host"],
        error_messages=["Connection timed out"],
        llm_attempts=0,
        state_hash="abc123def456",
    ))

    analyzer.record(StuckRecord(
        step=25,
        url="http://localhost:3000/admin/plugins/",
        page_title="Plugins",
        trigger="ABANDON",
        elapsed_s=8.3,
        recent_actions=["click NAV_LINK", "navigate /admin/"],
        form_fields=[],
        error_messages=[],
        rule_failures=[{"step": 24, "action": "click .btn", "errors": ["element not found"]}],
        llm_attempts=2,
        state_hash="xyz789",
    ))

    assert len(analyzer.records) == 2, f"Expected 2 records, got {len(analyzer.records)}"
    print(f"[PASS] Recorded {len(analyzer.records)} stuck incidents")

    # Generate report in a temp directory
    with tempfile.TemporaryDirectory() as tmpdir:
        report_path = analyzer.generate_report(tmpdir)

        # Check Markdown report
        assert os.path.exists(report_path), f"Report not found: {report_path}"
        assert report_path.endswith("stuck_paths_report.md")
        with open(report_path, "r") as f:
            md_text = f.read()
        assert "# Stuck Path Analysis Report" in md_text
        assert "TIMEOUT" in md_text
        assert "ABANDON" in md_text
        assert "authentication" in md_text.lower()
        assert "Total stuck incidents: 2" in md_text
        print(f"[PASS] Markdown report generated ({len(md_text)} chars)")

        # Check JSON report
        json_path = os.path.join(tmpdir, "stuck_paths.json")
        assert os.path.exists(json_path), f"JSON report not found: {json_path}"
        with open(json_path, "r") as f:
            data = json.load(f)
        assert len(data) == 2, f"Expected 2 JSON records, got {len(data)}"
        assert data[0]["trigger"] == "TIMEOUT"
        assert data[1]["trigger"] == "ABANDON"
        assert data[0]["elapsed_s"] == 12.5
        print("[PASS] JSON report generated with correct data")


# ---------------------------------------------------------------------------
# Test 3: _budget_check wrappers import correctly
# ---------------------------------------------------------------------------
def test_budget_check_wrappers():
    """Ensure the lazy-import wrappers in testing.py and form_ops.py load OK."""
    from strategies.testing import _budget_check as tb_check
    from strategies.form_ops import _budget_check as fb_check

    # Both should be callable
    assert callable(tb_check), "testing._budget_check is not callable"
    assert callable(fb_check), "form_ops._budget_check is not callable"

    # Test with mock context (budget not started → should not raise)
    class MockCtx:
        _step_start_time = 0.0
        _step_pause_start = 0.0
        _step_pause_accumulated = 0.0
        _current_step = 1

    ctx = MockCtx()
    tb_check(ctx, "test_wrapper")
    fb_check(ctx, "test_wrapper")
    print("[PASS] _budget_check wrappers import and execute correctly")


# ---------------------------------------------------------------------------
# Test 4: Budget check fires inside simulated expired context
# ---------------------------------------------------------------------------
def test_budget_check_fires_from_wrapper():
    from main import StepTimeBudgetExceeded, _STEP_TIME_BUDGET
    from strategies.testing import _budget_check

    class MockCtx:
        _step_start_time = time.time() - (_STEP_TIME_BUDGET + 2)
        _step_pause_start = 0.0
        _step_pause_accumulated = 0.0
        _current_step = 99

    ctx = MockCtx()
    raised = False
    try:
        _budget_check(ctx, "simulated_isp_loop")
    except StepTimeBudgetExceeded:
        raised = True
    assert raised, "Budget check wrapper did not raise when budget expired"
    print("[PASS] Budget check wrapper raises StepTimeBudgetExceeded correctly")


# ---------------------------------------------------------------------------
if __name__ == "__main__":
    print("=" * 60)
    print("Stuck Path Timeout Feature Tests")
    print("=" * 60)
    test_step_budget_exceeded()
    test_stuck_analyzer_report()
    test_budget_check_wrappers()
    test_budget_check_fires_from_wrapper()
    print("=" * 60)
    print("ALL TESTS PASSED")
    print("=" * 60)
