"""Tests for:
1. Visual Evidence Chain — screenshot_path, inferred_constraints serialization
2. Overlay & Modal Management — _dismiss_overlays, _has_visible_overlay
3. Semantic Similarity — find_similar_completed_state, Jaccard, element signatures
4. Results directory creation
5. ENV removal — _seed_resources no longer reads env vars
"""

import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from agent_framework import (
    DirectedGraph,
    InteractiveElement,
    NavigationEdge,
    StateNode,
)


# ─── 1. Visual Evidence Chain — StateNode new fields ─────────────────────────


class TestVisualEvidenceFields(unittest.TestCase):
    """screenshot_path and inferred_constraints on StateNode."""

    def test_default_screenshot_path_is_none(self):
        node = StateNode(ui_hash="h1", url="https://app/page")
        self.assertIsNone(node.screenshot_path)

    def test_set_screenshot_path(self):
        node = StateNode(ui_hash="h1", url="https://app/page")
        node.screenshot_path = "/results/2026/webgraph/h1.png"
        self.assertEqual(node.screenshot_path, "/results/2026/webgraph/h1.png")

    def test_default_inferred_constraints_empty(self):
        node = StateNode(ui_hash="h1", url="https://app/page")
        self.assertEqual(node.inferred_constraints, [])

    def test_set_inferred_constraints(self):
        node = StateNode(ui_hash="h1", url="https://app/page")
        node.inferred_constraints = [
            {"field_a": "START_DATE", "field_b": "END_DATE", "constraint_type": "temporal_order"}
        ]
        self.assertEqual(len(node.inferred_constraints), 1)
        self.assertEqual(node.inferred_constraints[0]["constraint_type"], "temporal_order")


# ─── 2. Serialization roundtrip for new fields ──────────────────────────────


class TestNewFieldsSerialization(unittest.TestCase):
    """screenshot_path and inferred_constraints persist through save/load."""

    def test_roundtrip_screenshot_path(self):
        g = DirectedGraph()
        sn = StateNode(ui_hash="s1", url="https://app/form")
        sn.screenshot_path = "/results/run1/webgraph/s1.png"
        g.add_state(sn)

        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            path = f.name
        try:
            g.save_to_file(path)
            g2 = DirectedGraph.load_from_file(path)
            self.assertEqual(g2.states["s1"].screenshot_path, "/results/run1/webgraph/s1.png")
        finally:
            os.unlink(path)

    def test_roundtrip_inferred_constraints(self):
        g = DirectedGraph()
        sn = StateNode(ui_hash="s2", url="https://app/form")
        sn.inferred_constraints = [
            {"field_a": "START_DATE", "field_b": "END_DATE", "constraint_type": "temporal_order"},
            {"field_a": "AMOUNT", "field_b": "BALANCE", "constraint_type": "numeric_bound"},
        ]
        g.add_state(sn)

        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:
            path = f.name
        try:
            g.save_to_file(path)
            g2 = DirectedGraph.load_from_file(path)
            self.assertEqual(len(g2.states["s2"].inferred_constraints), 2)
            self.assertEqual(g2.states["s2"].inferred_constraints[0]["constraint_type"], "temporal_order")
        finally:
            os.unlink(path)

    def test_roundtrip_missing_new_fields_defaults(self):
        """Old JSON without new fields should deserialize with defaults."""
        data = {
            "states": {
                "old1": {
                    "url": "https://app/old",
                    "is_virtual": False,
                    "isp_combos_tested": 0,
                    "isp_errors_caught": 0,
                    "success_captured": False,
                    "individual_isp_complete": False,
                    "causal_isp_complete": False,
                    "error_memory": {},
                    "elements": [],
                }
            },
            "edges": [],
            "functions": {},
        }
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False, mode="w") as f:
            json.dump(data, f)
            path = f.name
        try:
            g = DirectedGraph.load_from_file(path)
            self.assertIsNone(g.states["old1"].screenshot_path)
            self.assertEqual(g.states["old1"].inferred_constraints, [])
        finally:
            os.unlink(path)


# ─── 3. Semantic Similarity ─────────────────────────────────────────────────


class TestSemanticSimilarity(unittest.TestCase):
    """find_similar_completed_state and helpers."""

    def _make_elements(self, specs):
        """Create elements from [(role, tag, etype), ...]."""
        return [
            InteractiveElement(
                selector=f"#{role.lower()}", tag=tag, text=role,
                element_type=etype, semantic_role=role,
            )
            for role, tag, etype in specs
        ]

    def test_jaccard_identical(self):
        self.assertAlmostEqual(DirectedGraph._jaccard({1, 2, 3}, {1, 2, 3}), 1.0)

    def test_jaccard_disjoint(self):
        self.assertAlmostEqual(DirectedGraph._jaccard({1, 2}, {3, 4}), 0.0)

    def test_jaccard_partial(self):
        self.assertAlmostEqual(DirectedGraph._jaccard({1, 2, 3}, {2, 3, 4}), 0.5)

    def test_jaccard_empty(self):
        self.assertAlmostEqual(DirectedGraph._jaccard(set(), set()), 1.0)

    def test_element_signature(self):
        sn = StateNode(ui_hash="h1", url="https://app/form")
        sn.elements = self._make_elements([
            ("ACCOUNT", "input", "input"),
            ("PASSWORD", "input", "input"),
            ("SUBMIT", "button", "button"),
        ])
        sig = DirectedGraph._element_signature(sn)
        self.assertEqual(len(sig), 3)
        self.assertIn(("ACCOUNT", "input", "input"), sig)

    def test_find_similar_no_completed(self):
        g = DirectedGraph()
        sn1 = StateNode(ui_hash="h1", url="https://app/form1")
        sn1.elements = self._make_elements([("ACCOUNT", "input", "input")])
        g.add_state(sn1)
        self.assertIsNone(g.find_similar_completed_state("h1"))

    def test_find_similar_exact_match(self):
        g = DirectedGraph()
        sn1 = StateNode(ui_hash="h1", url="https://app/form1")
        sn1.elements = self._make_elements([
            ("ACCOUNT", "input", "input"),
            ("PASSWORD", "input", "input"),
        ])
        g.add_state(sn1)

        sn2 = StateNode(ui_hash="h2", url="https://app/form2")
        sn2.elements = self._make_elements([
            ("ACCOUNT", "input", "input"),
            ("PASSWORD", "input", "input"),
        ])
        sn2.success_captured = True
        sn2.individual_isp_complete = True
        sn2.causal_isp_complete = True
        g.add_state(sn2)

        result = g.find_similar_completed_state("h1")
        self.assertEqual(result, "h2")

    def test_find_similar_below_threshold(self):
        g = DirectedGraph()
        sn1 = StateNode(ui_hash="h1", url="https://app/form1")
        sn1.elements = self._make_elements([
            ("ACCOUNT", "input", "input"),
            ("PASSWORD", "input", "input"),
        ])
        g.add_state(sn1)

        sn2 = StateNode(ui_hash="h2", url="https://app/form2")
        sn2.elements = self._make_elements([
            ("NAME", "input", "input"),
            ("EMAIL", "input", "input"),
            ("PHONE", "input", "input"),
        ])
        sn2.success_captured = True
        sn2.individual_isp_complete = True
        sn2.causal_isp_complete = True
        g.add_state(sn2)

        result = g.find_similar_completed_state("h1")
        self.assertIsNone(result)

    def test_find_similar_picks_best(self):
        g = DirectedGraph()
        sn_current = StateNode(ui_hash="cur", url="https://app/cur")
        sn_current.elements = self._make_elements([
            ("ACCOUNT", "input", "input"),
            ("PASSWORD", "input", "input"),
            ("SUBMIT", "button", "button"),
        ])
        g.add_state(sn_current)

        # Poor match
        sn_poor = StateNode(ui_hash="poor", url="https://app/poor")
        sn_poor.elements = self._make_elements([
            ("ACCOUNT", "input", "input"),
            ("NAME", "input", "input"),
            ("EMAIL", "input", "input"),
            ("SUBMIT", "button", "button"),
        ])
        sn_poor.success_captured = True
        sn_poor.individual_isp_complete = True
        sn_poor.causal_isp_complete = True
        g.add_state(sn_poor)

        # Exact match
        sn_exact = StateNode(ui_hash="exact", url="https://app/exact")
        sn_exact.elements = self._make_elements([
            ("ACCOUNT", "input", "input"),
            ("PASSWORD", "input", "input"),
            ("SUBMIT", "button", "button"),
        ])
        sn_exact.success_captured = True
        sn_exact.individual_isp_complete = True
        sn_exact.causal_isp_complete = True
        g.add_state(sn_exact)

        result = g.find_similar_completed_state("cur")
        self.assertEqual(result, "exact")

    def test_find_similar_ignores_non_completed(self):
        g = DirectedGraph()
        sn1 = StateNode(ui_hash="h1", url="https://app/form1")
        sn1.elements = self._make_elements([("ACCOUNT", "input", "input")])
        g.add_state(sn1)

        sn2 = StateNode(ui_hash="h2", url="https://app/form2")
        sn2.elements = self._make_elements([("ACCOUNT", "input", "input")])
        sn2.success_captured = True  # Only 1 of 3 flags
        g.add_state(sn2)

        self.assertIsNone(g.find_similar_completed_state("h1"))


# ─── 4. Results directory creation ───────────────────────────────────────────


class TestResultsDirectory(unittest.TestCase):
    """_create_results_dir creates proper structure."""

    def test_create_results_dir_structure(self):
        from main import _create_results_dir
        with tempfile.TemporaryDirectory() as tmpdir:
            old_cwd = os.getcwd()
            try:
                os.chdir(tmpdir)
                with patch.dict(os.environ, {"AUT_NAME": "timeoff"}, clear=False):
                    result = _create_results_dir()
                self.assertTrue(os.path.isdir(result))
                self.assertTrue(os.path.isdir(os.path.join(result, "logs")))
                self.assertTrue(os.path.isdir(os.path.join(result, "webgraph")))
                self.assertTrue(os.path.isdir(os.path.join(result, "plantree")))
                self.assertTrue(result.startswith("results/"))
                self.assertIn("/timeoff/", result)
            finally:
                os.chdir(old_cwd)

    def test_refresh_results_aliases_aut_scope_skips_global_latest(self):
        from main import _refresh_results_aliases
        with tempfile.TemporaryDirectory() as tmpdir:
            old_cwd = os.getcwd()
            try:
                os.chdir(tmpdir)
                target = os.path.join("results", "run_timeoff")
                os.makedirs(target, exist_ok=True)
                with patch.dict(os.environ, {"RESULTS_ALIAS_SCOPE": "aut"}):
                    _refresh_results_aliases(
                        previous_path=None,
                        current_path=target,
                        aut_name="timeoff",
                    )
                self.assertFalse(os.path.lexists(os.path.join("results", "latest")))
                self.assertTrue(os.path.islink(os.path.join("results", "latest_timeoff")))
            finally:
                os.chdir(old_cwd)

    def test_refresh_results_aliases_does_not_create_legacy_run_symlink(self):
        from main import _refresh_results_aliases
        with tempfile.TemporaryDirectory() as tmpdir:
            old_cwd = os.getcwd()
            try:
                os.chdir(tmpdir)
                current = os.path.join("results", "20260429", "timeoff", "20260429_2324_timeoff_3m_10-5")
                previous = os.path.join("results", "20260429_2324_timeoff")
                os.makedirs(current, exist_ok=True)
                _refresh_results_aliases(
                    previous_path=previous,
                    current_path=current,
                    aut_name="timeoff",
                )
                self.assertFalse(os.path.lexists(previous))
                self.assertTrue(os.path.islink(os.path.join("results", "latest")))
                self.assertTrue(os.path.islink(os.path.join("results", "latest_timeoff")))
            finally:
                os.chdir(old_cwd)

    def test_candidate_results_dirs_discovers_nested_runs(self):
        from aiguide_standalone.launcher import _candidate_results_dirs
        with tempfile.TemporaryDirectory() as tmpdir:
            results_base = os.path.join(tmpdir, "results")
            nested = os.path.join(results_base, "20260429", "keystonejs", "20260429_1952_keystonejs_28m_51-31")
            os.makedirs(os.path.join(nested, "logs"), exist_ok=True)
            found = _candidate_results_dirs(Path(results_base), "keystonejs")
            self.assertEqual(len(found), 1)
            self.assertTrue(any(str(path.resolve()).endswith("20260429_1952_keystonejs_28m_51-31") for path in found))

    def test_launcher_refresh_results_aliases_repairs_stale_latest_aut_symlink(self):
        from aiguide_standalone.launcher import _refresh_results_aliases
        with tempfile.TemporaryDirectory() as tmpdir:
            results_base = Path(tmpdir) / "results"
            stale = results_base / "20260429" / "keystonejs" / "20260429_1952_keystonejs_28m_51-31"
            current = results_base / "20260430" / "keystonejs" / "20260430_1010_keystonejs"
            (stale / "logs").mkdir(parents=True, exist_ok=True)
            (current / "logs").mkdir(parents=True, exist_ok=True)
            now = time.time()
            os.utime(stale / "logs", (now - 100, now - 100))
            os.utime(current / "logs", (now + 100, now + 100))

            latest = results_base / "latest_keystonejs"
            latest.symlink_to(stale, target_is_directory=True)

            _refresh_results_aliases(results_base)

            self.assertEqual(latest.resolve(), current.resolve())

    def test_parallel_launcher_prefers_current_run_dir_over_stale_latest(self):
        from aiguide_standalone import parallel_launcher

        with tempfile.TemporaryDirectory() as tmpdir:
            results_base = Path(tmpdir) / "results"
            stale = results_base / "20260429" / "keystonejs" / "20260429_1952_keystonejs_28m_51-31"
            current = results_base / "20260429" / "keystonejs" / "20260429_2318_keystonejs"
            (stale / "logs").mkdir(parents=True, exist_ok=True)
            (current / "logs").mkdir(parents=True, exist_ok=True)
            (stale / "logs" / "agent_status.json").write_text(
                json.dumps({"started_at_epoch": 100.0}),
                encoding="utf-8",
            )
            now = time.time()
            os.utime(stale, (now - 10, now - 10))
            os.utime(current, (now + 10, now + 10))

            latest = results_base / "latest_keystonejs"
            latest.symlink_to(stale, target_is_directory=True)

            with patch.object(parallel_launcher, "RESULTS_ROOT", results_base):
                resolved = parallel_launcher._resolve_run_dir("keystonejs", run_started_at=180.0)

            self.assertEqual(resolved, current)

    def test_off_target_documentation_page_detects_manual_paths(self):
        from main import _is_off_target_documentation_page

        self.assertTrue(
            _is_off_target_documentation_page(
                "http://localhost:3100/doc/html/user.html",
                title="User Guide",
                text="Welcome to phpMyAdmin documentation",
            )
        )
        self.assertFalse(
            _is_off_target_documentation_page(
                "http://localhost:3100/index.php?route=%2Fdatabase%2Fstructure",
                title="phpMyAdmin",
                text="Database structure",
            )
        )


# ─── 5. ENV removal — _seed_resources doesn't read env vars ─────────────────


class TestEnvRemoval(unittest.TestCase):
    """_seed_resources must not use AUT_DEMO_USERNAME/PASSWORD from env."""

    def test_seed_resources_ignores_env_vars(self):
        from agent_framework import CredentialStore, ResourcePool
        from main import _seed_resources, AgentContext, SyntheticDataGenerator

        pool = ResourcePool()
        runtime = MagicMock()
        runtime.resource_pool = pool
        cred_store = MagicMock(spec=CredentialStore)
        cred_store.get_best.return_value = None

        ctx = AgentContext(
            runtime=runtime,
            perceptor=MagicMock(),
            cred_store=cred_store,
            viewport=MagicMock(),
            matcher=MagicMock(),
            generator=SyntheticDataGenerator(),
            aut_name="test",
            aut_url="http://localhost:3000",
        )

        # Set env vars that should be IGNORED
        with patch.dict(os.environ, {
            "AUT_DEMO_USERNAME": "should_not_use@test.com",
            "AUT_DEMO_PASSWORD": "should_not_use",
        }):
            _seed_resources(ctx)

        # No ACCOUNT or PASSWORD should be in the pool
        has_account = any(r.type == "ACCOUNT" for r in pool.all())
        self.assertFalse(has_account, "ENV credentials should NOT be seeded into ResourcePool")


# ─── 6. Overlay management helpers ──────────────────────────────────────────


class TestOverlayHelpers(unittest.TestCase):
    """Test _dismiss_overlays and _has_visible_overlay with mocked browser."""

    def test_has_visible_overlay_no_browser(self):
        from main import _has_visible_overlay, AgentContext
        ctx = MagicMock(spec=AgentContext)
        ctx.runtime = MagicMock()
        ctx.runtime.browser = MagicMock()
        # No 'page' attribute
        del ctx.runtime.browser.page
        self.assertFalse(_has_visible_overlay(ctx))

    def test_dismiss_overlays_no_browser(self):
        from main import _dismiss_overlays, AgentContext
        ctx = MagicMock(spec=AgentContext)
        ctx.runtime = MagicMock()
        ctx.runtime.browser = MagicMock()
        del ctx.runtime.browser.page
        self.assertEqual(_dismiss_overlays(ctx), 0)

    def test_has_visible_overlay_with_overlay(self):
        from main import _has_visible_overlay

        ctx = MagicMock()
        page = MagicMock()
        ctx.runtime.browser.page = page

        # First overlay selector check returns visible element
        visible_el = MagicMock()
        visible_el.is_visible.return_value = True
        page.query_selector.return_value = visible_el

        self.assertTrue(_has_visible_overlay(ctx))

    def test_has_visible_overlay_no_overlay(self):
        from main import _has_visible_overlay

        ctx = MagicMock()
        page = MagicMock()
        ctx.runtime.browser.page = page
        page.query_selector.return_value = None

        self.assertFalse(_has_visible_overlay(ctx))

    def test_dismiss_overlays_clicks_close(self):
        from main import _dismiss_overlays

        ctx = MagicMock()
        page = MagicMock()
        ctx.runtime.browser.page = page

        # First query_selector call: overlay found
        # Second call: overlay not found (dismissed)
        overlay_el = MagicMock()
        overlay_el.is_visible.return_value = True
        close_btn = MagicMock()
        close_btn.is_visible.return_value = True

        call_count = [0]
        def mock_query_selector(sel):
            call_count[0] += 1
            # First round: overlay visible
            if call_count[0] <= len(__import__('main')._OVERLAY_SELECTORS):
                if sel == ".datepicker":
                    return overlay_el
                return None
            # Close button
            if "close" in sel.lower():
                return close_btn
            return None

        page.query_selector.side_effect = mock_query_selector
        # Datepicker has no form fields — JS catch-all should return False
        page.evaluate.return_value = False
        count = _dismiss_overlays(ctx)
        self.assertGreaterEqual(count, 1)


if __name__ == "__main__":
    unittest.main()
