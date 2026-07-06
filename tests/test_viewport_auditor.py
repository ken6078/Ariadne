import unittest

from agent_framework import (
    PlanningNode,
    PlanningStatus,
    ResourceAwareViewport,
    VerificationAuditor,
    ViewportPort,
)


class TestResourceAwareViewport(unittest.TestCase):
    def test_resource_aware_viewport_implements_viewport_port(self):
        viewport = ResourceAwareViewport()
        self.assertIsInstance(viewport, ViewportPort)

    def test_filter_dom_by_goal_keeps_relevant_fields_and_removes_noise(self):
        viewport = ResourceAwareViewport()
        raw_dom = [
            {
                "tag": "input",
                "text": "",
                "attributes": {"id": "email", "name": "user_email", "placeholder": "Email"},
            },
            {
                "tag": "input",
                "text": "",
                "attributes": {"id": "password", "name": "password", "placeholder": "Password"},
            },
            {
                "tag": "div",
                "text": "Promo banner",
                "attributes": {"class": "advert-banner"},
            },
            {
                "tag": "footer",
                "text": "Copyright",
                "attributes": {},
            },
        ]
        node = PlanningNode(goal="login", pre_conditions=["EMAIL", "PASSWORD"])

        filtered = viewport.filter_dom_by_goal(raw_dom, node)
        tags = [item["tag"] for item in filtered]
        ids = [item["attributes"].get("id", "") for item in filtered]

        self.assertIn("input", tags)
        self.assertIn("email", ids)
        self.assertIn("password", ids)
        self.assertNotIn("footer", tags)


class TestVerificationAuditor(unittest.TestCase):
    def test_verify_action_result_success_from_status_code(self):
        auditor = VerificationAuditor()
        result = auditor.verify_action_result(
            page_proxy={"status_code": 200, "text": "Operation completed"},
            action_intent={"action": "submit"},
        )

        self.assertEqual(result.status, PlanningStatus.SUCCESS)

    def test_verify_action_result_failed_with_error_context(self):
        auditor = VerificationAuditor()
        result = auditor.verify_action_result(
            page_proxy={"status_code": 500, "text": "Internal Server Error"},
            action_intent={"action": "submit"},
        )

        self.assertEqual(result.status, PlanningStatus.FAILED)
        self.assertIn("HTTP 500", result.error_context)

    def test_verify_action_result_failed_on_failure_marker(self):
        auditor = VerificationAuditor()
        result = auditor.verify_action_result(
            page_proxy={"status_code": 200, "text": "invalid password"},
            action_intent={"action": "login"},
        )

        self.assertEqual(result.status, PlanningStatus.FAILED)


if __name__ == "__main__":
    unittest.main()
