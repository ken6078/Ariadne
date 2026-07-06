import json
import os
import tempfile
import unittest

from agent_framework import BlackBoxCoverageTracker, Resource, ResourcePool
from agent_framework.line_branch_coverage import LineBranchCoverageSnapshot, IstanbulImplementation


class _FakeCollector:
    def __init__(self):
        self.reset_called = 0

    def fetch_coverage_data(self):
        return {
            "statement_vector": [True, False, True],
            "branch_vector": [False, True],
        }

    def merge_coverage(self, new_data):
        self._snapshot = LineBranchCoverageSnapshot(
            line_vector=list(new_data.get("statement_vector", [])),
            branch_vector=list(new_data.get("branch_vector", [])),
        )

    def get_merged_snapshot(self) -> LineBranchCoverageSnapshot:
        return getattr(
            self,
            "_snapshot",
            LineBranchCoverageSnapshot(line_vector=[], branch_vector=[]),
        )

    def reset_coverage(self) -> None:
        self.reset_called += 1


class TestBlackBoxCoverageTracker(unittest.TestCase):
    def test_record_visit_hashes_simplified_dom_and_counts_interactive_elements(self):
        tracker = BlackBoxCoverageTracker()

        dom_a = "<html> <body><button id='b1'>Go</button><input name='x'/></body></html>"
        dom_b = "<html><body>\n<button id='b1'>Go</button>   <input name='x'/></body></html>"

        hash_a = tracker.record_visit(url="https://example.com", dom_content=dom_a)
        hash_b = tracker.record_visit(url="https://example.com", dom_content=dom_b)

        self.assertEqual(hash_a, hash_b)
        summary = tracker.generate_summary()
        self.assertEqual(summary["total_explored_pages"], 1)
        self.assertGreaterEqual(summary["total_interactive_elements"], 2)

    def test_log_action_deduplicates_same_edge(self):
        tracker = BlackBoxCoverageTracker()
        state_hash = tracker.record_visit(
            url="https://example.com/page",
            dom_content="<html><body><button>Submit</button></body></html>",
        )

        first = tracker.log_action(state_hash=state_hash, element_xpath="//*[@id='submit']")
        second = tracker.log_action(state_hash=state_hash, element_xpath="//*[@id='submit']")

        self.assertTrue(first)
        self.assertFalse(second)
        summary = tracker.generate_summary()
        self.assertEqual(summary["total_edges"], 1)

    def test_resource_milestone_records_step_and_token_for_new_type(self):
        tracker = BlackBoxCoverageTracker()
        tracker.record_visit(url="https://example.com", dom_content="<html><body><a href='/x'>x</a></body></html>")

        pool = ResourcePool()
        pool.add(Resource(type="ACCOUNT", value={"id": 1}))
        pool.add(Resource(type="ACCOUNT", value={"id": 2}))
        pool.add(Resource(type="PASSWORD", value={"id": 3}))

        tracker.observe_resource_pool(pool)
        summary = tracker.generate_summary()

        self.assertEqual(sorted(summary["resource_milestones"].keys()), ["ACCOUNT", "PASSWORD"])
        self.assertGreaterEqual(summary["causal_chain_depth"], 2)

    def test_save_to_disk_writes_json_payload(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            output_path = os.path.join(temp_dir, "coverage.json")
            tracker = BlackBoxCoverageTracker(output_path=output_path)
            state_hash = tracker.record_visit(
                url="https://example.com",
                dom_content="<html><body><button>Submit</button></body></html>",
            )
            tracker.log_action(state_hash=state_hash, element_xpath="//button[1]")

            written = tracker.save_to_disk()
            self.assertEqual(written, output_path)
            self.assertTrue(os.path.exists(output_path))

            with open(output_path, "r", encoding="utf-8") as file:
                payload = json.load(file)

            self.assertIn("summary", payload)
            self.assertIn("total_explored_pages", payload["summary"])
            self.assertIn("functionality_trigger_rate", payload["summary"])
            self.assertIn("causal_chain_depth", payload["summary"])

    def test_line_branch_coverage_is_collected_and_reported(self):
        original_scope = os.environ.get("AUT_COVERAGE_SCOPE")
        original_comparable = os.environ.get("AUT_BENCHMARK_COMPARABLE")
        original_experimental = os.environ.get("AUT_COVERAGE_EXPERIMENTAL")
        try:
            os.environ["AUT_COVERAGE_SCOPE"] = "full-app"
            os.environ["AUT_BENCHMARK_COMPARABLE"] = "1"
            os.environ["AUT_COVERAGE_EXPERIMENTAL"] = "0"
            collector = _FakeCollector()
            tracker = BlackBoxCoverageTracker(telemetry_collector=collector)

            tracker.on_signal(
                source="auditor",
                signal_type="audit_completed",
                payload={
                    "browser_state": {
                        "url": "https://example.com",
                        "html": "<html><body><button>Submit</button></body></html>",
                        "clicked_locator": "//button[1]",
                    }
                },
            )

            summary = tracker.generate_summary()
            self.assertEqual(summary["line_coverage_rate"], 66.67)
            self.assertEqual(summary["branch_coverage_rate"], 50.0)
            self.assertEqual(summary["covered_lines"], 2)
            self.assertEqual(summary["total_lines"], 3)
            self.assertEqual(summary["covered_branches"], 1)
            self.assertEqual(summary["total_branches"], 2)
            self.assertEqual(summary["statement_coverage_per_action"], 66.67)
            self.assertEqual(summary["coverage_trust"]["tier"], "comparable")
            self.assertEqual(summary["coverage_trust"]["comparable_line_coverage_rate"], 66.67)
            # P35: reset_coverage no longer called — Istanbul accumulates naturally
            self.assertEqual(collector.reset_called, 0)
        finally:
            if original_scope is None:
                os.environ.pop("AUT_COVERAGE_SCOPE", None)
            else:
                os.environ["AUT_COVERAGE_SCOPE"] = original_scope
            if original_comparable is None:
                os.environ.pop("AUT_BENCHMARK_COMPARABLE", None)
            else:
                os.environ["AUT_BENCHMARK_COMPARABLE"] = original_comparable
            if original_experimental is None:
                os.environ.pop("AUT_COVERAGE_EXPERIMENTAL", None)
            else:
                os.environ["AUT_COVERAGE_EXPERIMENTAL"] = original_experimental

    def test_coverage_trust_marks_partial_scope_from_env(self):
        original_scope = os.environ.get("AUT_COVERAGE_SCOPE")
        original_comparable = os.environ.get("AUT_BENCHMARK_COMPARABLE")
        try:
            os.environ["AUT_COVERAGE_SCOPE"] = "backend-only"
            os.environ["AUT_BENCHMARK_COMPARABLE"] = "0"
            tracker = BlackBoxCoverageTracker(telemetry_collector=_FakeCollector())
            tracker.collect_whitebox_for_state("state-a")
            summary = tracker.generate_summary()
            self.assertEqual(summary["coverage_trust"]["tier"], "partial")
            self.assertIsNone(summary["coverage_trust"]["comparable_line_coverage_rate"])
            self.assertEqual(summary["coverage_trust"]["coverage_scope"], "backend-only")
        finally:
            if original_scope is None:
                os.environ.pop("AUT_COVERAGE_SCOPE", None)
            else:
                os.environ["AUT_COVERAGE_SCOPE"] = original_scope
            if original_comparable is None:
                os.environ.pop("AUT_BENCHMARK_COMPARABLE", None)
            else:
                os.environ["AUT_BENCHMARK_COMPARABLE"] = original_comparable

    def test_load_code_coverage_baseline_merges_vectors(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            baseline_path = os.path.join(temp_dir, "coverage.json")
            with open(baseline_path, "w", encoding="utf-8") as file:
                json.dump({
                    "code_coverage": {
                        "line_vector": [False, True, False, False],
                        "branch_vector": [True, False, False],
                    }
                }, file)

            tracker = BlackBoxCoverageTracker()
            summary = tracker.load_code_coverage_baseline(baseline_path)

            self.assertEqual(summary["covered_lines"], 1)
            self.assertEqual(summary["total_lines"], 4)
            self.assertEqual(summary["covered_branches"], 1)
            self.assertEqual(summary["total_branches"], 3)

            collector = _FakeCollector()
            tracker._telemetry_collector = collector
            tracker.collect_whitebox_for_state("state-a")

            merged = tracker.generate_summary()
            self.assertEqual(merged["covered_lines"], 3)
            self.assertEqual(merged["total_lines"], 4)
            self.assertEqual(merged["covered_branches"], 2)
            self.assertEqual(merged["total_branches"], 3)

    def test_browser_payload_merges_without_vector_index_drift(self):
        telemetry = IstanbulImplementation(base_url="http://localhost:9")
        tracker = BlackBoxCoverageTracker(telemetry_collector=telemetry)

        browser_payload = {
            "coverage": {
                "/app/client/a.js": {
                    "path": "/app/client/a.js",
                    "statementMap": {"0": {"start": {"line": 1}, "end": {"line": 1}}},
                    "branchMap": {"0": {"line": 1, "type": "if", "locations": [{}, {}]}},
                    "s": {"0": 1},
                    "b": {"0": [1, 0]},
                }
            }
        }
        server_payload = {
            "istanbul_payload": {
                "/app/server/b.js": {
                    "path": "/app/server/b.js",
                    "statementMap": {
                        "0": {"start": {"line": 1}, "end": {"line": 1}},
                        "1": {"start": {"line": 2}, "end": {"line": 2}},
                    },
                    "branchMap": {"0": {"line": 2, "type": "if", "locations": [{}, {}]}},
                    "s": {"0": 0, "1": 1},
                    "b": {"0": [0, 1]},
                }
            }
        }

        self.assertTrue(tracker.merge_browser_whitebox_payload("state-a", browser_payload))
        telemetry.merge_coverage(server_payload)
        tracker._apply_whitebox_snapshot("state-a", telemetry.get_merged_snapshot())

        summary = tracker.generate_summary()
        self.assertEqual(summary["covered_lines"], 2)
        self.assertEqual(summary["total_lines"], 3)
        self.assertEqual(summary["covered_branches"], 2)
        self.assertEqual(summary["total_branches"], 4)


if __name__ == "__main__":
    unittest.main()
