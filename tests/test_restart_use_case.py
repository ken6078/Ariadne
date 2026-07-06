import unittest

from agent_framework import (
    DirectedGraph,
    ExecutionHistory,
    NavigationEdge,
    PlanningNode,
    PlanningStatus,
    Resource,
    ResourcePool,
    RestartPlanUseCase,
    StateNode,
    TaskGraph,
)


class TestRestartPlanUseCase(unittest.TestCase):
    def test_should_restart_on_threshold_or_environment_crash(self):
        use_case = RestartPlanUseCase(
            planning_tree=TaskGraph(),
            resource_pool=ResourcePool(),
            directed_graph=DirectedGraph(),
            execution_history=ExecutionHistory(),
            restart_threshold=3,
        )

        self.assertTrue(use_case.should_restart(failure_count=3, failure_reason="any"))
        self.assertTrue(use_case.should_restart(failure_count=1, failure_reason="Environment crash detected"))
        self.assertFalse(use_case.should_restart(failure_count=1, failure_reason="minor validation error"))

    def test_restart_resets_statuses_keeps_resources_and_cleans_graph(self):
        tree = TaskGraph()
        parent = PlanningNode(goal="submit", status=PlanningStatus.ACTIVE)
        child = PlanningNode(goal="fill", status=PlanningStatus.FAILED)
        done = PlanningNode(goal="open", status=PlanningStatus.SUCCESS)
        tree.add_node(parent)
        tree.add_node(child)
        tree.add_node(done)
        tree.add_dependency("submit", child)
        tree.add_dependency("submit", done)

        pool = ResourcePool()
        pool.add(Resource(type="CREDENTIAL", value={"user": "demo"}))
        pool.add(Resource(type="FORM_TOKEN", value={"token": "t"}))

        graph = DirectedGraph()
        s1 = StateNode(ui_hash="s1", url="https://example.com/1")
        s2 = StateNode(ui_hash="s2", url="https://example.com/2")
        graph.add_state(s1)
        graph.add_temporary_state(s2)
        edge = NavigationEdge(action_type="Click", target_locator="#next")
        graph.add_transition("s1", "s2", edge)
        graph.mark_edge_failure(edge)

        history = ExecutionHistory()
        use_case = RestartPlanUseCase(
            planning_tree=tree,
            resource_pool=pool,
            directed_graph=graph,
            execution_history=history,
            restart_threshold=3,
        )

        use_case.restart(
            failed_goal="submit",
            failure_reason="environment crash",
            keep_resources=["CREDENTIAL"],
        )

        self.assertEqual(tree.get_node("submit").status, PlanningStatus.PENDING)
        self.assertEqual(tree.get_node("fill").status, PlanningStatus.PENDING)
        self.assertEqual(tree.get_node("open").status, PlanningStatus.SUCCESS)

        kept_types = [resource.type for resource in pool.all()]
        self.assertEqual(kept_types, ["CREDENTIAL"])

        self.assertNotIn("s2", graph.states)
        self.assertEqual(graph.get_failure_weight(edge), 0)

        self.assertEqual(len(history.failure_contexts), 1)
        self.assertEqual(history.failure_contexts[0].failed_goal, "submit")


if __name__ == "__main__":
    unittest.main()
