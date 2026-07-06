import unittest

from agent_framework import (
    CoverageTracker,
    PlanningNode,
    PlanningStatus,
    PlaywrightAuditor,
    Resource,
    ResourcePool,
    StateNode,
    TaskGraph,
    TaskOrchestrator,
)
from agent_framework.core import ActionIntent


class TestCoverageTrackerStructuralCoverage(unittest.TestCase):
    def test_track_state_visit_records_unique_page_and_edge_coverage(self):
        tracker = CoverageTracker()

        page = StateNode(
            ui_hash="ui-1",
            url="https://example.com/login",
            captured_resources=[
                Resource(type="VIEWPORT_INTERACTIVE_TOTAL", value={"count": 4}),
                Resource(type="CLICKED_COMPONENT", value={"id": "#email"}),
            ],
        )
        tracker.track_state_visit(page)

        page_second_click = StateNode(
            ui_hash="ui-1",
            url="https://example.com/login",
            captured_resources=[
                Resource(type="VIEWPORT_INTERACTIVE_TOTAL", value={"count": 4}),
                Resource(type="CLICKED_COMPONENT", value={"id": "#submit"}),
            ],
        )
        tracker.track_state_visit(page_second_click)

        summary = tracker.generate_summary()
        self.assertEqual(summary["new_pages_discovered"], 1)
        self.assertIn("ui-1|https://example.com/login", summary["edge_coverage_by_page"])
        self.assertEqual(summary["edge_coverage_by_page"]["ui-1|https://example.com/login"], 50.0)


class TestCoverageTrackerFunctionalCoverage(unittest.TestCase):
    def test_track_goal_completion_and_resource_output_rate(self):
        tracker = CoverageTracker()

        node_a = PlanningNode(goal="open_page", status=PlanningStatus.SUCCESS)
        node_b = PlanningNode(goal="fill_form", status=PlanningStatus.FAILED)
        node_c = PlanningNode(goal="submit_form", status=PlanningStatus.SUCCESS)

        tracker.track_goal_completion(node_a)
        tracker.track_goal_completion(node_b)
        tracker.track_goal_completion(node_c)

        pool = ResourcePool()
        pool.add(Resource(type="PAGE_READY", value={"ok": True}))
        pool.add(Resource(type="FORM_FILLED", value={"ok": True}))
        tracker.track_resource_unlock(pool)

        summary = tracker.generate_summary()
        self.assertEqual(summary["tracked_goals"], 3)
        self.assertEqual(summary["successful_goals"], 2)
        self.assertAlmostEqual(summary["goal_success_ratio"], 2 / 3, places=4)
        self.assertEqual(summary["resource_output_rate"], 2)
        self.assertEqual(summary["unlocked_resource_labels"], ["FORM_FILLED", "PAGE_READY"])


class TestCoverageTrackerObserverIntegration(unittest.TestCase):
    def test_observer_listens_to_orchestrator_and_auditor_signals(self):
        tracker = CoverageTracker()

        graph = TaskGraph()
        graph.add_node(PlanningNode(goal="open_page", post_conditions=["PAGE_READY"]))
        graph.add_node(
            PlanningNode(goal="fill_form", pre_conditions=["PAGE_READY"], post_conditions=["FORM_FILLED"])
        )
        graph.add_node(
            PlanningNode(goal="submit_form", pre_conditions=["FORM_FILLED"], post_conditions=["DONE"])
        )

        pool = ResourcePool()
        orchestrator = TaskOrchestrator(planning_tree=graph, resource_pool=pool)
        orchestrator.register_observer(tracker)

        auditor = PlaywrightAuditor()
        auditor.register_observer(tracker)

        plan = orchestrator.plan("submit_form")
        self.assertEqual([node.goal for node in plan], ["open_page", "fill_form", "submit_form"])

        first_node = graph.get_node("open_page")
        first_node.status = PlanningStatus.FAILED
        orchestrator.notify_node_status_changed(first_node)
        first_node.status = PlanningStatus.SUCCESS
        orchestrator.notify_node_status_changed(first_node)

        orchestrator.notify_causal_repair_attempt(succeeded=True)

        status = auditor.audit_action(
            browser_state={
                "url": "https://example.com/login",
                "html": "<html><body>Welcome</body></html>",
                "page_text": "Welcome back",
                "viewport_total_interactive": 3,
                "clicked_component": "#submit",
            },
            intent=ActionIntent(action_type="click", target_locator="#submit", parameters={}),
        )
        self.assertEqual(status, PlanningStatus.SUCCESS)

        summary = tracker.generate_summary()
        self.assertEqual(summary["new_pages_discovered"], 1)
        self.assertGreaterEqual(summary["token_estimate"], 1)
        self.assertEqual(summary["causal_repair_attempts"], 1)
        self.assertEqual(summary["causal_repair_successes"], 2)
        self.assertGreater(summary["causal_repair_success_rate"], 0.0)


if __name__ == "__main__":
    unittest.main()
