import unittest

from agent_framework import FuzzyMatcher


class TestFuzzyMatcher(unittest.TestCase):
    def test_best_match_prefers_email_account_field(self):
        matcher = FuzzyMatcher()
        candidates = [
            {
                "selector": "#email_inp",
                "placeholder": "Email",
                "name": "username",
                "aria_label": "",
                "id": "email_inp",
                "text": "",
                "type": "text",
                "score": "2",
            },
            {
                "selector": "#submit_login",
                "placeholder": "",
                "name": "",
                "aria_label": "Login",
                "id": "submit_login",
                "text": "Login",
                "type": "submit",
                "score": "1",
            },
        ]

        result = matcher.best_match(candidates, semantic_targets=["ACCOUNT"])

        self.assertIsNotNone(result)
        assert result is not None
        self.assertEqual(result.selector, "#email_inp")

    def test_best_match_returns_none_when_no_semantic_signal(self):
        matcher = FuzzyMatcher()
        candidates = [
            {
                "selector": "#random",
                "placeholder": "",
                "name": "",
                "aria_label": "",
                "id": "random",
                "text": "",
                "type": "button",
                "score": "0",
            }
        ]

        result = matcher.best_match(candidates, semantic_targets=["ACCOUNT"])

        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
