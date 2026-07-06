import unittest

from agent_framework import (
    CausalRecoveryLogic,
    PlanningNode,
    PlanningStatus,
    Resource,
    ResourceDrivenDispatcher,
    ResourcePool,
    TaskGraph,
)


class TestResourceDrivenDispatcher(unittest.TestCase):
    def test_get_next_executable_node_activates_ready_pending_node(self):
        graph = TaskGraph()
        node = PlanningNode(goal="submit", pre_conditions=["FORM_FILLED"])
        graph.add_node(node)

        pool = ResourcePool()
        pool.add(Resource(type="FORM_FILLED", value={"ok": True}))

        dispatcher = ResourceDrivenDispatcher()
        selected = dispatcher.get_next_executable_node(graph, pool)

        self.assertIsNotNone(selected)
        self.assertEqual(selected.goal, "submit")
        self.assertEqual(selected.status, PlanningStatus.ACTIVE)

    def test_get_next_executable_node_generates_prerequisite_when_missing(self):
        graph = TaskGraph()
        target = PlanningNode(goal="submit", pre_conditions=["FORM_FILLED"])
        producer = PlanningNode(goal="fill_form", post_conditions=["FORM_FILLED"])
        graph.add_node(target)
        graph.add_node(producer)

        pool = ResourcePool()

        dispatcher = ResourceDrivenDispatcher()
        selected = dispatcher.get_next_executable_node(graph, pool)

        self.assertIsNotNone(selected)
        self.assertEqual(selected.goal, "fill_form")
        self.assertEqual(selected.status, PlanningStatus.ACTIVE)
        self.assertIn("fill_form", [child.goal for child in target.child_nodes])
        self.assertEqual(target.status, PlanningStatus.PENDING)


class TestCausalRecoveryLogic(unittest.TestCase):
    def test_recover_inserts_producer_and_resets_failed_node(self):
        graph = TaskGraph()
        failed = PlanningNode(
            goal="submit",
            pre_conditions=["FORM_FILLED"],
            status=PlanningStatus.FAILED,
        )
        producer = PlanningNode(goal="fill_form", post_conditions=["FORM_FILLED"])
        graph.add_node(failed)
        graph.add_node(producer)

        pool = ResourcePool()

        recovered = CausalRecoveryLogic().recover(graph, pool, failed_goal="submit")

        self.assertTrue(recovered)
        self.assertIn("fill_form", [child.goal for child in failed.child_nodes])
        self.assertEqual(failed.status, PlanningStatus.PENDING)

    def test_recover_returns_false_when_no_producer(self):
        graph = TaskGraph()
        failed = PlanningNode(
            goal="submit",
            pre_conditions=["FORM_FILLED"],
            status=PlanningStatus.FAILED,
        )
        graph.add_node(failed)

        pool = ResourcePool()

        recovered = CausalRecoveryLogic().recover(graph, pool, failed_goal="submit")

        self.assertFalse(recovered)
        self.assertEqual(failed.status, PlanningStatus.FAILED)


if __name__ == "__main__":
    unittest.main()
