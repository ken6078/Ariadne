import json
import os
import tempfile
import unittest
from urllib.error import HTTPError
from urllib.request import urlopen


class TestRealworldProxyCompose(unittest.TestCase):
    def test_realworld_compose_uses_proxy_adapter_and_local_image(self):
        compose_path = os.path.join(
            os.path.dirname(__file__),
            "..",
            "docker",
            "temac_candidates",
            "realworld_candidate_3203.yml",
        )
        with open(compose_path, "r", encoding="utf-8") as handle:
            compose = handle.read()
        self.assertIn("image: realworld:latest", compose)
        self.assertIn('"3203:3203"', compose)
        self.assertIn('"3217:3217"', compose)
        self.assertIn('PORT: "3203"', compose)
        self.assertIn('VITE_BACKEND_PORT: "3217"', compose)
        self.assertIn('vite --host 0.0.0.0 --port ${PORT:-3203}', compose)
        self.assertIn('"yarn start:api"', compose)
        self.assertIn("3210:6969", compose)
        self.assertIn("istanbul_proxy_adapter.js", compose)
        self.assertIn('CYPRESS_COVERAGE: "true"', compose)
        self.assertIn("UPSTREAM_COVERAGE_URL: \"http://127.0.0.1:3217/__coverage__\"", compose)
        self.assertIn("UPSTREAM_RESET_URL: \"http://127.0.0.1:3217/testData/seed\"", compose)
        self.assertIn("UPSTREAM_RESET_METHOD: \"POST\"", compose)

    def test_proxy_adapter_file_contains_standard_endpoints(self):
        adapter_path = os.path.join(
            os.path.dirname(__file__),
            "..",
            "docker",
            "istanbul_proxy_adapter.js",
        )
        with open(adapter_path, "r", encoding="utf-8") as handle:
            adapter = handle.read()
        self.assertIn("/coverage/object", adapter)
        self.assertIn("/coverage/reset", adapter)
        self.assertIn("normalizeCoveragePayload", adapter)
        self.assertIn("UPSTREAM_RESET_METHOD", adapter)


if __name__ == "__main__":
    unittest.main()
