import unittest

from aiguide_standalone.core.graph_plan_context import family_key, summarize_graph_plan_context


class GraphPlanContextTests(unittest.TestCase):
    def test_family_key_normalizes_ids_and_tokens(self):
        self.assertEqual(family_key("http://localhost:3001/users/edit/123/"), "/users/edit/:id")
        self.assertEqual(family_key("http://localhost:4567/topic/abcdef1234567890"), "/topic/:token")
        self.assertEqual(family_key("http://localhost:4567/"), "/")
        self.assertEqual(family_key("http://localhost:3201/#/admin/user-edit/123"), "/admin/user-edit/:id")
        self.assertNotEqual(
            family_key("http://localhost:3201/#/admin/user-edit"),
            family_key("http://localhost:3201/#/admin/invitation-edit"),
        )

    def test_summarizes_graph_and_plan_attention(self):
        webgraph = {
            "raw_state_count": 8,
            "unique_url_count": 4,
            "url_transition_count": 6,
            "pages": [
                {
                    "url": "http://localhost:3001/users/edit/2",
                    "state_count": 6,
                    "states": [
                        {"success_captured": True, "dead_end": False, "element_count": 50},
                        {"success_captured": False, "dead_end": False, "element_count": 45},
                    ],
                },
                {
                    "url": "http://localhost:3001/audit/email",
                    "state_count": 4,
                    "states": [
                        {"success_captured": False, "dead_end": True, "element_count": 18},
                    ],
                },
                {
                    "url": "http://localhost:3001/settings/departments",
                    "state_count": 1,
                    "states": [
                        {"success_captured": False, "dead_end": False, "element_count": 35},
                    ],
                },
            ],
        }
        plantree = [
            {"step": 1, "nodes": [{"goal": "fill_form", "status": "DONE"}]},
            {
                "step": 2,
                "nodes": [
                    {
                        "goal": "submit_form",
                        "status": "PENDING",
                        "motivation": "submit valid employee form",
                        "pre_conditions": ["FORM_FILLED"],
                        "post_conditions": ["SUBMITTED"],
                    }
                ],
            },
        ]

        ctx = summarize_graph_plan_context(
            webgraph=webgraph,
            plantree=plantree,
            current_url="http://localhost:3001/audit/email",
            step=10,
        ).to_dict()

        self.assertEqual(ctx["current_family"], "/audit/email")
        self.assertEqual(ctx["loop_risk"], "high")
        self.assertEqual(ctx["productive_families"][0]["family"], "/users/edit/:id")
        self.assertEqual(ctx["dead_end_families"][0]["family"], "/audit/email")
        self.assertEqual(ctx["frontier_hints"][0]["family"], "/settings/departments")
        self.assertEqual(ctx["pending_plan"][0]["goal"], "submit_form")
        self.assertTrue(ctx["attention_notes"])

    def test_frontier_hints_skip_visited_families(self):
        webgraph = {
            "pages": [
                {
                    "url": "http://localhost:3201/#/account/requests",
                    "state_count": 1,
                    "states": [{"element_count": 9}],
                },
                {
                    "url": "http://localhost:3201/#/account/calendar",
                    "state_count": 1,
                    "states": [{"element_count": 4}],
                },
            ],
        }

        ctx = summarize_graph_plan_context(
            webgraph=webgraph,
            plantree=[],
            current_url="http://localhost:3201/#/home",
            visited_urls=["http://localhost:3201#/account/requests"],
        ).to_dict()

        self.assertEqual(
            [item["family"] for item in ctx["frontier_hints"]],
            ["/account/calendar"],
        )


if __name__ == "__main__":
    unittest.main()
