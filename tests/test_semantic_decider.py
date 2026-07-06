import unittest

from aiguide_standalone.core.semantic_decider import LogicalAction, SemanticDecider


class FakeBackend:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def chat(self, system, user, *, temperature=0.3, max_tokens=1024):
        self.calls.append({
            "system": system,
            "user": user,
            "temperature": temperature,
            "max_tokens": max_tokens,
        })
        return self.response


class SemanticDeciderTests(unittest.TestCase):
    def setUp(self):
        self.decider = SemanticDecider()
        self.snapshot = {
            "url": "http://example.test/login",
            "title": "Login",
            "ready_state": "complete",
            "page_type": "login",
            "elements": [
                {
                    "observer_id": "el_secret",
                    "selector": "#email",
                    "tag": "input",
                    "role": "textbox",
                    "type": "email",
                    "text": "",
                    "aria_label": "",
                    "placeholder": "Email",
                    "name": "email",
                    "disabled": False,
                },
                {
                    "observer_id": "el_button",
                    "selector": "button:nth-of-type(1)",
                    "tag": "button",
                    "role": "",
                    "type": "submit",
                    "text": "Sign in",
                    "aria_label": "",
                    "placeholder": "",
                    "name": "",
                    "disabled": False,
                },
            ],
        }

    def test_parse_valid_payload(self):
        action = self.decider.parse_logical_action({
            "action_type": "type",
            "intent": "enter account email",
            "target_description": "email input",
            "input_text": "user@example.test",
            "confidence": 1.7,
            "rationale": "login form is visible",
        })

        self.assertEqual(action.action_type, "fill")
        self.assertEqual(action.target_description, "email input")
        self.assertEqual(action.input_text, "user@example.test")
        self.assertEqual(action.confidence, 1.0)

    def test_invalid_or_locator_like_payload_becomes_skip(self):
        action = self.decider.parse_logical_action({
            "action_type": "click",
            "intent": "use selector directly",
            "target_description": "#submit",
            "confidence": 0.8,
        })

        self.assertEqual(action.action_type, "skip")
        self.assertEqual(action.target_description, "")

    def test_scroll_keeps_only_valid_direction(self):
        action = self.decider.parse_logical_action({
            "action_type": "scroll",
            "intent": "look for more controls",
            "scroll_direction": "down",
            "confidence": 0.4,
        })

        self.assertEqual(action.action_type, "scroll")
        self.assertEqual(action.scroll_direction, "down")

    def test_build_prompt_separates_logic_from_location(self):
        system, user = self.decider.build_prompt(
            self.snapshot,
            goal="log in and explore the admin area",
            recent_actions=[{"action": "click", "target": "login link", "result": "opened login page"}],
            graph_plan_context={
                "current_family": "/login",
                "loop_risk": "medium",
                "frontier_hints": [{"family": "/admin"}],
                "attention_notes": ["Prefer a meaningful transition."],
            },
        )

        combined = f"{system}\n{user}"
        self.assertIn("Semantic Decider", combined)
        self.assertIn("do not output selectors", combined.lower())
        self.assertIn("Widget Matcher", combined)
        self.assertIn("Graph/Plan working memory", combined)
        self.assertIn("/admin", combined)
        self.assertIn("Email", combined)
        self.assertNotIn("#email", combined)
        self.assertNotIn("el_secret", combined)

    def test_decide_with_backend_returns_logical_action(self):
        backend = FakeBackend(
            '{"action_type":"click","intent":"submit login form",'
            '"target_description":"sign in button","confidence":0.73,'
            '"rationale":"credentials are already filled"}'
        )

        action = self.decider.decide_with_backend(
            backend,
            self.snapshot,
            goal="complete login",
            recent_actions=["filled email", "filled password"],
        )

        self.assertIsInstance(action, LogicalAction)
        self.assertEqual(action.action_type, "click")
        self.assertEqual(action.target_description, "sign in button")
        self.assertAlmostEqual(action.confidence, 0.73)
        self.assertEqual(len(backend.calls), 1)
        self.assertEqual(backend.calls[0]["temperature"], 0.2)


if __name__ == "__main__":
    unittest.main()
