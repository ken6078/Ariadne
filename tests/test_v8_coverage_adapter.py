from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
ADAPTER_PATH = ROOT / "docker" / "v8_coverage_adapter.py"
SPEC = importlib.util.spec_from_file_location("v8_coverage_adapter", ADAPTER_PATH)
assert SPEC is not None
ADAPTER = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(ADAPTER)


class TestV8CoverageAdapter(unittest.TestCase):
    def test_v8_to_istanbul_converts_function_ranges(self):
        payload = [
            {
                "url": "file:///app/server.js",
                "functions": [
                    {
                        "functionName": "covered",
                        "ranges": [
                            {"startOffset": 0, "endOffset": 10, "count": 3},
                            {"startOffset": 3, "endOffset": 5, "count": 1},
                        ],
                    },
                    {
                        "functionName": "missed",
                        "ranges": [
                            {"startOffset": 11, "endOffset": 20, "count": 0},
                        ],
                    },
                ],
            },
            {
                "url": "node:internal/modules/cjs/loader",
                "functions": [
                    {"ranges": [{"startOffset": 0, "endOffset": 1, "count": 99}]},
                ],
            },
        ]
        result = ADAPTER.v8_to_istanbul(payload)
        self.assertEqual(set(result), {"app/server.js"})
        self.assertEqual(result["app/server.js"]["s"], {"0": 3, "1": 1, "2": 0})
        self.assertEqual(result["app/server.js"]["b"], {"0": [1]})

    def test_should_exclude_node_modules_by_default(self):
        self.assertFalse(ADAPTER.should_include_script("file:///app/node_modules/pkg/index.js"))
        self.assertTrue(ADAPTER.should_include_script("file:///app/src/index.js"))


if __name__ == "__main__":
    unittest.main()
