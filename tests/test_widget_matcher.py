import unittest

from aiguide_standalone.core.widget_matcher import WidgetMatcher


class TestWidgetMatcher(unittest.TestCase):
    def test_best_prefers_semantic_button_for_click(self):
        snapshot = {
            "elements": [
                {
                    "observer_id": "el_random",
                    "selector": "#random",
                    "tag": "a",
                    "text": "About",
                    "bbox": {"x": 0, "y": 0, "width": 50, "height": 20},
                },
                {
                    "observer_id": "el_save",
                    "selector": "button[type=\"submit\"]",
                    "tag": "button",
                    "type": "submit",
                    "text": "Save changes",
                    "aria_label": "Save",
                    "bbox": {"x": 100, "y": 80, "width": 120, "height": 40},
                },
            ]
        }

        match = WidgetMatcher().best(snapshot, target_description="save form", action_type="click")

        self.assertIsNotNone(match)
        assert match is not None
        self.assertEqual(match.observer_id, "el_save")
        self.assertEqual(match.selector, "button[type=\"submit\"]")
        self.assertEqual(match.click_point, (160, 100))
        self.assertTrue(any("tag_matches_action" in reason for reason in match.reasons))

    def test_rank_uses_synonyms_for_login(self):
        snapshot = {
            "elements": [
                {
                    "observer_id": "el_signin",
                    "selector": "#signin",
                    "tag": "button",
                    "text": "Sign in",
                    "bbox": {"x": 10, "y": 20, "width": 80, "height": 30},
                }
            ]
        }

        matches = WidgetMatcher().rank(snapshot, target_description="login", action_type="click")

        self.assertEqual(len(matches), 1)
        self.assertEqual(matches[0].observer_id, "el_signin")

    def test_no_match_without_signal(self):
        snapshot = {
            "elements": [
                {
                    "observer_id": "el_about",
                    "selector": "#about",
                    "tag": "a",
                    "text": "About",
                    "bbox": {"x": 10, "y": 20, "width": 80, "height": 30},
                }
            ]
        }

        self.assertIsNone(
            WidgetMatcher().best(snapshot, target_description="delete account", action_type="click")
        )

    def test_fill_rejects_link_even_when_semantic_text_matches(self):
        snapshot = {
            "elements": [
                {
                    "observer_id": "el_date_link",
                    "selector": "#date-help",
                    "tag": "a",
                    "text": "Start date",
                    "bbox": {"x": 10, "y": 20, "width": 80, "height": 30},
                },
                {
                    "observer_id": "el_date_input",
                    "selector": "#start-date",
                    "tag": "input",
                    "placeholder": "Start date",
                    "bbox": {"x": 10, "y": 60, "width": 120, "height": 30},
                },
            ]
        }

        match = WidgetMatcher().best(
            snapshot,
            target_description="start date input",
            action_type="fill",
        )

        self.assertIsNotNone(match)
        assert match is not None
        self.assertEqual(match.observer_id, "el_date_input")
        self.assertEqual(match.confidence, "strong")

    def test_generic_only_widget_match_is_weak(self):
        snapshot = {
            "elements": [
                {
                    "observer_id": "el_generic",
                    "selector": "#generic",
                    "tag": "input",
                    "placeholder": "Date",
                    "bbox": {"x": 10, "y": 20, "width": 80, "height": 30},
                }
            ]
        }

        match = WidgetMatcher().best(snapshot, target_description="date input", action_type="fill")

        self.assertIsNotNone(match)
        assert match is not None
        self.assertEqual(match.confidence, "weak")


if __name__ == "__main__":
    unittest.main()
