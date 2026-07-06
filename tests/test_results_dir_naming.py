import os
import tempfile
import unittest
from types import SimpleNamespace

import aiguide_standalone.main as main_mod


class _Tracker:
    def current_line_pct(self):
        return 0.05

    def current_branch_pct(self):
        return 0.0


class TestResultsDirNaming(unittest.TestCase):
    def test_rename_results_dir_preserves_subpercent_coverage_in_suffix(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            results_dir = os.path.join(tmpdir, "20260610_2218_4gaboards_role-value")
            os.makedirs(results_dir, exist_ok=True)
            ctx = SimpleNamespace(
                results_dir=results_dir,
                aut_name="4gaboards",
                runtime=SimpleNamespace(blackbox_coverage_tracker=_Tracker()),
                _run_start_time=0,
            )
            original_time = main_mod.time.time
            try:
                main_mod.time.time = lambda: 60
                main_mod._rename_results_dir_with_duration(ctx)
            finally:
                main_mod.time.time = original_time

            self.assertTrue(ctx.results_dir.endswith("_1m_0.1-0.0"))
            self.assertTrue(os.path.isdir(ctx.results_dir))
