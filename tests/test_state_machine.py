import unittest

from agent_framework import (
    IllegalStateTransitionError,
    PlanningNode,
    PlanningStatus,
    TaskGraph,
    TransitionValidator,
)


class TestTransitionValidator(unittest.TestCase):
    def test_illegal_transition_pending_to_success_raises(self):
        validator = TransitionValidator()
        node = PlanningNode(goal="task")

        with self.assertRaises(IllegalStateTransitionError):
            node.transition_to(PlanningStatus.SUCCESS, validator=validator)

    def test_failed_to_pending_requires_compensation(self):
        validator = TransitionValidator()
        node = PlanningNode(goal="task", status=PlanningStatus.FAILED)

        with self.assertRaises(IllegalStateTransitionError):
            node.transition_to(PlanningStatus.PENDING, validator=validator)

        node.transition_to(
            PlanningStatus.PENDING,
            validator=validator,
            compensation_reset=True,
        )
        self.assertEqual(node.status, PlanningStatus.PENDING)

    def test_success_is_immutable_without_restart(self):
        validator = TransitionValidator()
        node = PlanningNode(goal="task", status=PlanningStatus.SUCCESS)

        with self.assertRaises(IllegalStateTransitionError):
            node.transition_to(PlanningStatus.FAILED, validator=validator)


class TestCascadeEffect(unittest.TestCase):
    def test_parent_fails_when_required_child_failed_without_alternative(self):
        graph = TaskGraph()
        parent = PlanningNode(
            goal="parent",
            status=PlanningStatus.ACTIVE,
            required_child_goals=["child_a"],
        )
        child_a = PlanningNode(goal="child_a", status=PlanningStatus.ACTIVE)
        graph.add_node(parent)
        graph.add_node(child_a)
        graph.add_dependency("parent", child_a)

        graph.update_node_status("child_a", PlanningStatus.FAILED)

        self.assertEqual(parent.status, PlanningStatus.FAILED)

    def test_parent_not_failed_if_alternative_path_exists(self):
        graph = TaskGraph()
        parent = PlanningNode(
            goal="parent",
            status=PlanningStatus.ACTIVE,
            required_child_goals=["child_a"],
            alternative_child_goals={"child_a": ["child_b"]},
        )
        child_a = PlanningNode(goal="child_a", status=PlanningStatus.ACTIVE)
        child_b = PlanningNode(goal="child_b", status=PlanningStatus.PENDING)
        graph.add_node(parent)
        graph.add_node(child_a)
        graph.add_node(child_b)
        graph.add_dependency("parent", child_a)
        graph.add_dependency("parent", child_b)

        graph.update_node_status("child_a", PlanningStatus.FAILED)

        self.assertEqual(parent.status, PlanningStatus.ACTIVE)

    def test_parent_success_when_all_required_children_success(self):
        graph = TaskGraph()
        parent = PlanningNode(
            goal="parent",
            status=PlanningStatus.ACTIVE,
            required_child_goals=["child_a", "child_b"],
        )
        child_a = PlanningNode(goal="child_a", status=PlanningStatus.ACTIVE)
        child_b = PlanningNode(goal="child_b", status=PlanningStatus.ACTIVE)
        graph.add_node(parent)
        graph.add_node(child_a)
        graph.add_node(child_b)
        graph.add_dependency("parent", child_a)
        graph.add_dependency("parent", child_b)

        graph.update_node_status("child_a", PlanningStatus.SUCCESS)
        self.assertEqual(parent.status, PlanningStatus.ACTIVE)
        graph.update_node_status("child_b", PlanningStatus.SUCCESS)

        self.assertEqual(parent.status, PlanningStatus.SUCCESS)


if __name__ == "__main__":
    unittest.main()
