import unittest

from agent_framework import (
    CausalRecoveryLogic,
    PlanningNode,
    PlanningStatus,
    ResourcePool,
    TaskGraph,
    UnresolvableDependencyError,
)


class MockEmptyDiscovery:
    """Discovery that does NOT provide any VIP_TOKEN producer."""

    def discover_provider(self, resource_type: str) -> None:
        return None

    def discover_providers(self, resource_type: str) -> None:
        return None


class TestRecoveryFailureOnMissingDiscovery(unittest.TestCase):
    def test_no_provider_leaves_node_failed_and_raises_unresolvable_error(self):
        """
        Verify that when a missing resource has no provider in the discovery,
        handle_failure raises UnresolvableDependencyError and the graph remains unchanged.
        """
        resource_pool = ResourcePool()
        task_graph = TaskGraph()

        # Create a sensitive task that requires VIP_TOKEN
        sensitive_task = PlanningNode(goal="sensitive_action", pre_conditions=["VIP_TOKEN"])
        task_graph.add_node(sensitive_task)

        # Transition to FAILED state
        task_graph.update_node_status("sensitive_action", PlanningStatus.ACTIVE)
        task_graph.update_node_status("sensitive_action", PlanningStatus.FAILED)

        # Create empty discovery (no VIP_TOKEN provider)
        discovery = MockEmptyDiscovery()

        # Recovery logic without any graph/pool initialization
        recovery = CausalRecoveryLogic()

        # Attempt to resolve the failure
        with self.assertRaises(UnresolvableDependencyError) as cm:
            recovery.handle_failure(
                failed_node=sensitive_task,
                error_context={
                    "task_graph": task_graph,
                    "resource_pool": resource_pool,
                    "missing_resource": "VIP_TOKEN",
                    "discovery": discovery,
                },
            )

        # Verify error message
        self.assertIn("VIP_TOKEN", str(cm.exception))
        self.assertIn("sensitive_action", str(cm.exception))

    def test_graph_unchanged_when_no_provider_found(self):
        """
        Verify that the task graph is not modified when no provider can be discovered.
        """
        resource_pool = ResourcePool()
        task_graph = TaskGraph()

        sensitive_task = PlanningNode(goal="sensitive_action", pre_conditions=["VIP_TOKEN"])
        task_graph.add_node(sensitive_task)

        task_graph.update_node_status("sensitive_action", PlanningStatus.ACTIVE)
        task_graph.update_node_status("sensitive_action", PlanningStatus.FAILED)

        initial_child_count = len(sensitive_task.child_nodes)
        initial_graph_size = len(task_graph.iter_nodes())

        discovery = MockEmptyDiscovery()
        recovery = CausalRecoveryLogic()

        try:
            recovery.handle_failure(
                failed_node=sensitive_task,
                error_context={
                    "task_graph": task_graph,
                    "resource_pool": resource_pool,
                    "missing_resource": "VIP_TOKEN",
                    "discovery": discovery,
                },
            )
        except UnresolvableDependencyError:
            pass

        # Verify graph did not change
        self.assertEqual(len(sensitive_task.child_nodes), initial_child_count)
        self.assertEqual(len(task_graph.iter_nodes()), initial_graph_size)

    def test_node_remains_failed_on_unresolvable_dependency(self):
        """
        Verify that the node status remains FAILED (or transitions to TERMINATED)
        when the dependency cannot be resolved.
        """
        resource_pool = ResourcePool()
        task_graph = TaskGraph()

        sensitive_task = PlanningNode(goal="sensitive_action", pre_conditions=["VIP_TOKEN"])
        task_graph.add_node(sensitive_task)

        task_graph.update_node_status("sensitive_action", PlanningStatus.ACTIVE)
        task_graph.update_node_status("sensitive_action", PlanningStatus.FAILED)

        discovery = MockEmptyDiscovery()
        recovery = CausalRecoveryLogic()

        try:
            recovery.handle_failure(
                failed_node=sensitive_task,
                error_context={
                    "task_graph": task_graph,
                    "resource_pool": resource_pool,
                    "missing_resource": "VIP_TOKEN",
                    "discovery": discovery,
                },
            )
        except UnresolvableDependencyError:
            pass

        # Node should remain in FAILED state
        self.assertEqual(sensitive_task.status, PlanningStatus.FAILED)

    def test_recover_returns_false_on_unresolvable_dependency(self):
        """
        Verify that the recover method catches UnresolvableDependencyError
        and returns False, maintaining backward compatibility.
        """
        resource_pool = ResourcePool()
        task_graph = TaskGraph()

        sensitive_task = PlanningNode(goal="sensitive_action", pre_conditions=["VIP_TOKEN"])
        task_graph.add_node(sensitive_task)

        task_graph.update_node_status("sensitive_action", PlanningStatus.ACTIVE)
        task_graph.update_node_status("sensitive_action", PlanningStatus.FAILED)

        recovery = CausalRecoveryLogic(task_graph=task_graph, resource_pool=resource_pool)

        result = recovery.recover(
            task_graph=task_graph,
            resource_pool=resource_pool,
            failed_goal="sensitive_action",
        )

        # recover should return False (not raise)
        self.assertFalse(result)


if __name__ == "__main__":
    unittest.main()
