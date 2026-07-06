import json
import tempfile
import unittest
from pathlib import Path

from aiguide_standalone.core.credential_vault import CredentialVault


class TestCredentialVault(unittest.TestCase):
    def test_ephemeral_credential_is_available_only_in_current_instance(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "credential_vault.json"
            path.write_text(json.dumps({"nodebb": []}), encoding="utf-8")

            vault = CredentialVault(str(path))
            vault.add_ephemeral(
                "gadael",
                "admin",
                "vector@selab.com",
                "selab1623",
                origin="bootstrap:minimal_login_account",
            )
            self.assertEqual(vault.list_roles("gadael"), ["admin"])
            self.assertEqual(
                vault.reveal_secret("gadael", "admin")["username"],
                "vector@selab.com",
            )

            reloaded = CredentialVault(str(path))
            self.assertEqual(reloaded.list_roles("gadael"), [])


if __name__ == "__main__":
    unittest.main()
