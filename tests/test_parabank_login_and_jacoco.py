import os
import sys
import tempfile
import unittest
import importlib.util
from unittest.mock import MagicMock


sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from agent_framework.credential_store import Credential
from strategies.blackbox_login import (
    _build_registration_profile,
    _credential_entry_suspicious,
    _protected_verify_paths_for_aut,
    discover_credentials_blackbox,
)

_ADAPTER_PATH = os.path.join(os.path.dirname(__file__), "..", "docker", "jacoco_http_adapter.py")
_SPEC = importlib.util.spec_from_file_location("jacoco_http_adapter", _ADAPTER_PATH)
assert _SPEC and _SPEC.loader
_MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)
parse_xml_to_istanbul = _MODULE.parse_xml_to_istanbul


class TestParabankRegistrationProfile(unittest.TestCase):
    def test_parabank_uses_plain_username_and_realistic_required_fields(self):
        profile = _build_registration_profile(
            "parabank",
            "agent_cc9ujo@test.local",
            "Passw0rd!",
            "Agent Tester",
        )
        self.assertEqual(profile["username"], "agentcc9ujo")
        self.assertEqual(profile["zip"], "90210")
        self.assertEqual(profile["ssn"], "123456789")
        self.assertEqual(profile["confirm_password"], "Passw0rd!")

    def test_protected_verify_paths_include_overview_for_parabank(self):
        paths = _protected_verify_paths_for_aut("parabank")
        self.assertIn("/overview.htm", paths)
        self.assertIn("/openaccount.htm", paths)

    def test_realworld_verify_paths_prefer_known_authenticated_routes(self):
        paths = _protected_verify_paths_for_aut("realworld")
        self.assertIn("/", paths)
        self.assertIn("/personal", paths)
        self.assertIn("/bankaccounts", paths)
        self.assertIn("/notifications", paths)
        self.assertIn("/user/settings", paths)
        self.assertNotIn("/public/dashboard", paths)
        self.assertNotIn("/panel", paths)

    def test_4gaboards_verify_paths_avoid_public_dashboard(self):
        paths = _protected_verify_paths_for_aut("4gaboards")
        self.assertIn("/settings/profile", paths)
        self.assertIn("/settings/account", paths)
        self.assertNotIn("/public/dashboard", paths)


class TestCredentialDiscovery(unittest.TestCase):
    def test_self_registration_verified_on_login_page_is_treated_as_suspicious(self):
        self.assertTrue(
            _credential_entry_suspicious(
                "self_registration",
                "http://localhost:3202/parabank/login.htm",
            )
        )

    def test_discover_credentials_skips_failed_and_suspicious_verified_entries(self):
        ctx = MagicMock()
        ctx.aut_name = "parabank"
        ctx.enable_vault_credentials = False
        ctx.vault = None
        ctx.cred_store.get_credentials.return_value = [
            Credential(
                username="agent@test.local",
                password="Passw0rd!",
                status="verified",
                origin="self_registration",
                verified_url="http://localhost:3202/parabank/login.htm",
            ),
            Credential(
                username="bad-user",
                password="bad-pass",
                status="failed",
            ),
            Credential(
                username="bootstrap-user",
                password="good-pass",
                status="untested",
            ),
        ]

        chosen = discover_credentials_blackbox(ctx)
        self.assertEqual(chosen, {"username": "bootstrap-user", "password": "good-pass"})


class TestJacocoAdapter(unittest.TestCase):
    def test_parse_xml_to_istanbul_generates_statement_and_branch_maps(self):
        xml = """<?xml version="1.0" encoding="UTF-8"?>
<report name="demo">
  <package name="com/example">
    <sourcefile name="Sample.java">
      <line nr="10" mi="0" ci="3" mb="0" cb="0"/>
      <line nr="11" mi="1" ci="0" mb="1" cb="1"/>
      <line nr="12" mi="0" ci="2" mb="0" cb="2"/>
    </sourcefile>
  </package>
</report>
"""
        with tempfile.NamedTemporaryFile("w", suffix=".xml", delete=False) as handle:
            handle.write(xml)
            xml_path = handle.name
        try:
            payload = parse_xml_to_istanbul(xml_path)
        finally:
            os.unlink(xml_path)

        self.assertIn("com/example/Sample.java", payload)
        sample = payload["com/example/Sample.java"]
        self.assertEqual(sample["s"], {"0": 3, "1": 0, "2": 2})
        self.assertEqual(sample["b"], {"0": [1, 1], "1": [2, 0]})


if __name__ == "__main__":
    unittest.main()
