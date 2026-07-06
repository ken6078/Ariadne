import unittest

from agent_framework import (
    CausalReviser,
    DirectedGraph,
    FailureSignal,
    InMemoryEventPublisher,
    NavigationEdge,
    PlanningNode,
    Resource,
    ResourcePool,
    StateNode,
    TaskGraph,
    TaskOrchestrator,
    PathFinder,
    PlanningStatus,
)


class TestTaskOrchestrator(unittest.TestCase):
    def test_plan_generates_subtask_path_for_missing_resources(self):
        graph = TaskGraph()
        goal = PlanningNode(
            goal="submit_form",
            pre_conditions=["form_filled"],
            post_conditions=["submitted"],
        )
        producer = PlanningNode(
            goal="fill_form",
            pre_conditions=["target_page_opened"],
            post_conditions=["form_filled"],
        )
        opener = PlanningNode(
            goal="open_target_page",
            post_conditions=["target_page_opened"],
        )
        graph.add_node(goal)
        graph.add_node(producer)
        graph.add_node(opener)

        pool = ResourcePool()
        orchestrator = TaskOrchestrator(planning_tree=graph, resource_pool=pool)

        path = orchestrator.plan("submit_form")

        self.assertEqual([node.goal for node in path], ["open_target_page", "fill_form", "submit_form"])
        self.assertIn("fill_form", [child.goal for child in goal.child_nodes])

    def test_plan_skips_generation_when_resource_is_available(self):
        graph = TaskGraph()
        goal = PlanningNode(
            goal="submit_form",
            pre_conditions=["form_filled"],
            post_conditions=["submitted"],
        )
        producer = PlanningNode(
            goal="fill_form",
            post_conditions=["form_filled"],
        )
        graph.add_node(goal)
        graph.add_node(producer)

        pool = ResourcePool()
        pool.add(Resource(type="form_filled", value={"ok": True}))
        orchestrator = TaskOrchestrator(planning_tree=graph, resource_pool=pool)

        path = orchestrator.plan("submit_form")

        self.assertEqual([node.goal for node in path], ["submit_form"])
        self.assertEqual(goal.child_nodes, [])


class TestCausalReviser(unittest.TestCase):
    def test_reviser_marks_failed_and_publishes_resource_missing_event(self):
        graph = TaskGraph()
        goal = PlanningNode(
            goal="submit_form",
            pre_conditions=["form_filled"],
        )
        graph.add_node(goal)
        publisher = InMemoryEventPublisher()
        orchestrator = TaskOrchestrator(planning_tree=graph, resource_pool=ResourcePool())

        reviser = CausalReviser(
            planning_tree=graph,
            event_publisher=publisher,
            task_orchestrator=orchestrator,
        )
        updated = reviser.revise(
            FailureSignal(
                failed_goal="submit_form",
                reason="resource consumed: form_filled",
                missing_resource_type="form_filled",
            )
        )

        self.assertTrue(updated)
        self.assertEqual(goal.status, PlanningStatus.FAILED)
        self.assertEqual(len(publisher.events), 1)
        self.assertEqual(publisher.events[0].missing_resource_type, "form_filled")

    def test_reviser_returns_false_when_resource_cannot_be_inferred(self):
        graph = TaskGraph()
        graph.add_node(
            PlanningNode(
                goal="submit_form",
                pre_conditions=[],
            )
        )
        publisher = InMemoryEventPublisher()

        reviser = CausalReviser(planning_tree=graph, event_publisher=publisher)
        updated = reviser.revise(
            FailureSignal(
                failed_goal="submit_form",
                reason="generic error",
                missing_resource_type="",
            )
        )

        self.assertFalse(updated)
        self.assertEqual(graph.get_node("submit_form").status, PlanningStatus.FAILED)
        self.assertEqual(len(publisher.events), 0)


class TestPathFinder(unittest.TestCase):
    def test_shortest_path_in_directed_graph(self):
        graph = DirectedGraph()
        s1 = StateNode(ui_hash="s1", url="https://app/page1")
        s2 = StateNode(ui_hash="s2", url="https://app/page2")
        s3 = StateNode(ui_hash="s3", url="https://app/page3")
        graph.add_state(s1)
        graph.add_state(s2)
        graph.add_state(s3)
        graph.add_transition("s1", "s2", NavigationEdge(action_type="Click", target_locator="#next"))
        graph.add_transition("s2", "s3", NavigationEdge(action_type="Click", target_locator="#final"))
        graph.register_functionality("s3", "checkout")

        finder = PathFinder(directed_graph=graph)
        path = finder.shortest_path(current_state=s1, target_function="checkout")

        self.assertEqual(len(path), 2)
        self.assertEqual(path[0].target_locator, "#next")
        self.assertEqual(path[1].target_locator, "#final")


if __name__ == "__main__":
    unittest.main()
