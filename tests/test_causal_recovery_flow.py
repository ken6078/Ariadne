import unittest

from agent_framework import (
    CausalRecoveryLogic,
    PlanningNode,
    PlanningStatus,
    ResourceDrivenDispatcher,
    ResourcePool,
    TaskGraph,
    VerificationResult,
)


class MockDiscovery:
    def discover_provider(self, resource_type: str) -> PlanningNode | None:
        if resource_type == "ACCOUNT":
            return PlanningNode(goal="register", post_conditions=["ACCOUNT"])
        return None


class MockAuditor:
    def audit_login_without_account(self) -> VerificationResult:
        return VerificationResult(
            status=PlanningStatus.FAILED,
            error_context="missing_resource:ACCOUNT",
            evidence={"missing_resource": "ACCOUNT"},
        )


class TestCausalRecoveryFlow(unittest.TestCase):
    def test_login_failure_triggers_register_compensation(self):
        resource_pool = ResourcePool()
        task_graph = TaskGraph()
        login_task = PlanningNode(goal="login", pre_conditions=["ACCOUNT"])
        task_graph.add_node(login_task)

        discovery = MockDiscovery()
        dispatcher = ResourceDrivenDispatcher()

        selected = dispatcher.select_next_node(task_graph=task_graph, resource_pool=resource_pool)
        self.assertIsNone(selected)
        self.assertEqual(login_task.status, PlanningStatus.PENDING)

        task_graph.update_node_status("login", PlanningStatus.ACTIVE)
        task_graph.update_node_status("login", PlanningStatus.FAILED)

        audit = MockAuditor().audit_login_without_account()
        self.assertEqual(audit.status, PlanningStatus.FAILED)

        recovery = CausalRecoveryLogic(task_graph=task_graph, resource_pool=resource_pool)
        rebuilt_graph = recovery.handle_failure(
            failed_node=login_task,
            error_context={
                "missing_resource": "ACCOUNT",
                "discovery": discovery,
                "auditor_error_context": audit.error_context,
            },
        )

        register_task = rebuilt_graph.get_node("register")
        self.assertIsNotNone(register_task)
        self.assertIn("register", [child.goal for child in login_task.child_nodes])
        self.assertEqual(login_task.status, PlanningStatus.PENDING)


if __name__ == "__main__":
    unittest.main()
