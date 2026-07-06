import unittest

from aiguide_standalone.scripts.redact_sensitive_logs import redact_text


class TestSensitiveLogRedaction(unittest.TestCase):
    def test_redacts_api_token_and_sensitive_assignments(self):
        source = (
            "+ OPENAI_API_KEY=OPENAI_API_KEY_REDACTED\n"
            "AUTH_BOOTSTRAP_USERNAME=vector@selab.com\n"
            "AUTH_BOOTSTRAP_PASSWORD='secret-value'\n"
            "[AuthBootstrap] Verified Gadael admin login: vector@selab.com\n"
            "fill PASSWORD -> input[name=\"password\"] = 'secret-value' (source=vault)\n"
            "Attempting vault admin login as 'vector@selab.com' (reason=test)\n"
            "Trying known credentials: vector@selab.com\n"
            "safe_setting=visible\n"
        )
        result = redact_text(source)
        self.assertNotIn("sk-proj-", result)
        self.assertNotIn("secret-value", result)
        self.assertNotIn("vector@selab.com", result)
        self.assertIn("OPENAI_API_KEY=[REDACTED]", result)
        self.assertIn("AUTH_BOOTSTRAP_USERNAME=[REDACTED]", result)
        self.assertIn("AUTH_BOOTSTRAP_PASSWORD='[REDACTED]'", result)
        self.assertIn("[AuthBootstrap] Verified Gadael admin login: [REDACTED]", result)
        self.assertIn("fill PASSWORD -> input[name=\"password\"] = '[REDACTED]'", result)
        self.assertIn("Attempting vault admin login as [REDACTED]", result)
        self.assertIn("Trying known credentials: [REDACTED]", result)
        self.assertIn("safe_setting=visible", result)


if __name__ == "__main__":
    unittest.main()
