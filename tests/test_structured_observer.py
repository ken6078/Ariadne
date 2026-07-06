import unittest

from aiguide_standalone.core.structured_observer import capture_structured_observer_snapshot


class FakePage:
    url = "http://example.test/form"

    def evaluate(self, _script, max_elements):
        self.max_elements = max_elements
        return {
            "title": "Example",
            "ready_state": "complete",
            "viewport": {"width": 1280, "height": 720, "scroll_x": 0, "scroll_y": 0},
            "elements": [
                {
                    "selector": "#email",
                    "tag": "input",
                    "role": "",
                    "type": "email",
                    "name": "email",
                    "text": "",
                    "aria_label": "Email",
                    "bbox": {"x": 10, "y": 20, "width": 200, "height": 30},
                },
                {
                    "selector": "button[type=\"submit\"]",
                    "tag": "button",
                    "role": "",
                    "type": "submit",
                    "text": "Save",
                    "aria_label": "",
                    "bbox": {"x": 10, "y": 60, "width": 80, "height": 30},
                },
            ],
        }


class TestStructuredObserver(unittest.TestCase):
    def test_capture_assigns_stable_observer_ids(self):
        page = FakePage()
        snapshot = capture_structured_observer_snapshot(
            page,
            state={"url": page.url, "title": "State title"},
            step=7,
            max_elements=25,
        )

        self.assertEqual(page.max_elements, 25)
        self.assertEqual(snapshot["schema_version"], 1)
        self.assertEqual(snapshot["step"], 7)
        self.assertEqual(snapshot["url"], page.url)
        self.assertEqual(snapshot["element_count"], 2)
        self.assertTrue(snapshot["elements"][0]["observer_id"].startswith("el_"))
        self.assertNotEqual(
            snapshot["elements"][0]["observer_id"],
            snapshot["elements"][1]["observer_id"],
        )


if __name__ == "__main__":
    unittest.main()
