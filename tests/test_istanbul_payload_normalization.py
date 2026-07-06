import unittest

from agent_framework.line_branch_coverage import IstanbulHttpCoverageCollector


class TestIstanbulPayloadNormalization(unittest.TestCase):
    def test_collect_unwraps_top_level_coverage_envelope(self):
        collector = IstanbulHttpCoverageCollector("http://example.test")
        collector._get_json = lambda _url: {  # type: ignore[method-assign]
            "coverage": {
                "/tmp/app.ts": {
                    "s": {"0": 1, "1": 0},
                    "b": {"0": [1, 0]},
                    "f": {"0": 1},
                }
            }
        }

        snapshot = collector.collect()

        self.assertEqual(snapshot.line_vector, [True, False])
        self.assertEqual(snapshot.branch_vector, [True, False])

    def test_collect_ignores_non_coverage_top_level_entries(self):
        collector = IstanbulHttpCoverageCollector("http://example.test")
        collector._get_json = lambda _url: {  # type: ignore[method-assign]
            "meta": {"status": "ok"},
            "/tmp/app.ts": {
                "s": {"0": 1},
                "b": {"0": [0, 1]},
            },
        }

        snapshot = collector.collect()

        self.assertEqual(snapshot.line_vector, [True])
        self.assertEqual(snapshot.branch_vector, [False, True])
