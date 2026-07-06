import json
import tempfile
import unittest
from pathlib import Path

from aiguide_standalone import rewind_test


class TestRewindTest(unittest.TestCase):
    def test_build_plan_extracts_productive_logic_and_probe_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            run_dir = Path(tmp) / "results" / "timeoff" / "20260524_1200_timeoff"
            logs = run_dir / "logs"
            logs.mkdir(parents=True)
            (logs / "logic_test_cases.json").write_text(json.dumps({
                "test_cases": [
                    {
                        "task_id": 1,
                        "target_url": "http://localhost:3001/audit/email",
                        "description": "No gain",
                        "result": "no_effect",
                        "line_delta": 0.0,
                        "branch_delta": 0.0,
                        "metadata": {
                            "grounded_actions": [{"type": "click", "target": "#filter"}],
                        },
                    },
                    {
                        "task_id": 2,
                        "target_url": "http://localhost:3001/audit/email",
                        "description": "Gain",
                        "result": "coverage_gain",
                        "line_delta": 1.2,
                        "branch_delta": 0.0,
                        "metadata": {
                            "grounded_actions": [
                                {"type": "click", "target": "#book_time_off_btn"},
                                {"type": "fill", "target": "#start_date", "value": "2023-10-01"},
                            ],
                        },
                    },
                ],
            }), encoding="utf-8")
            (logs / "verified_probe_reports.json").write_text(json.dumps([
                {
                    "call": 1,
                    "verified": True,
                    "url": "http://localhost:3001/calendar",
                    "candidate": {"selector": "#book_time_off_btn", "action_name": "click", "label": "New absence"},
                    "micro_deep_delta": {"line": 0.1, "branch": 0.0},
                },
                {
                    "call": 2,
                    "verified": False,
                    "url": "http://localhost:3001/calendar",
                    "candidate": {"selector": "#noise", "action_name": "click", "label": "Noise"},
                    "micro_deep_delta": {"line": 0.0, "branch": 0.0},
                },
            ]), encoding="utf-8")

            plan = rewind_test.build_rewind_plan(run_dir)

        self.assertEqual(plan["aut"], "timeoff")
        self.assertEqual(plan["base_url"], "http://localhost:3001")
        self.assertEqual(plan["count"], 2)
        self.assertEqual([entry["id"] for entry in plan["replays"]], ["logic:2", "probe:1"])
        self.assertEqual(plan["replays"][0]["actions"][1]["target"], "#start_date")

    def test_include_unproductive_keeps_no_effect_entries(self):
        with tempfile.TemporaryDirectory() as tmp:
            logs = Path(tmp) / "nodebb_run" / "logs"
            logs.mkdir(parents=True)
            (logs / "logic_test_cases.json").write_text(json.dumps({
                "test_cases": [{
                    "task_id": "x",
                    "target_url": "http://localhost:4567/admin",
                    "description": "No gain",
                    "result": "no_effect",
                    "metadata": {"grounded_actions": [{"type": "click", "target": "#settings-menu"}]},
                }],
            }), encoding="utf-8")

            plan = rewind_test.build_rewind_plan(logs, include_unproductive=True)

        self.assertEqual(plan["count"], 1)
        self.assertEqual(plan["aut"], "nodebb")
        self.assertEqual(plan["replays"][0]["id"], "logic:x")

    def test_coverage_rate_from_istanbul_payload(self):
        rates = rewind_test._coverage_rates_from_istanbul({
            "/app/a.js": {
                "s": {"0": 1, "1": 0},
                "b": {"0": [1, 0], "1": [0, 0]},
            }
        })

        self.assertEqual(rates["line"], 50.0)
        self.assertEqual(rates["branch"], 25.0)


if __name__ == "__main__":
    unittest.main()
