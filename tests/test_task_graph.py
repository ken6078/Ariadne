import unittest

from agent_framework import (
    NavigationEdge,
    PlanningNode,
    PlanningStatus,
    Resource,
    ResourcePool,
    ResourceStatus,
    StateNode,
    TaskGraph,
)


class TestTaskGraph(unittest.TestCase):
    def test_add_dependency_adds_child_node(self):
        graph = TaskGraph()
        parent = PlanningNode(goal="fill_form")
        child = PlanningNode(goal="open_target_page")

        graph.add_node(parent)
        graph.add_dependency("fill_form", child)

        self.assertEqual(len(parent.child_nodes), 1)
        self.assertEqual(parent.child_nodes[0].goal, "open_target_page")
        self.assertIn("open_target_page", graph.nodes)

    def test_add_dependency_raises_when_parent_missing(self):
        graph = TaskGraph()
        child = PlanningNode(goal="open_target_page")

        with self.assertRaises(KeyError):
            graph.add_dependency("fill_form", child)

    def test_resolve_node_returns_true_when_required_resources_exist(self):
        graph = TaskGraph()
        graph.add_node(
            PlanningNode(
                goal="fill_form",
                pre_conditions=["target_page_opened", "form_schema"],
                post_conditions=["form_filled"],
            )
        )
        graph.add_resource(Resource(type="target_page_opened", value={"url": "x"}))
        graph.add_resource(Resource(type="form_schema", value={"fields": []}))

        self.assertTrue(graph.resolve_node("fill_form"))

    def test_resolve_node_returns_false_when_resource_missing_or_consumed(self):
        graph = TaskGraph()
        graph.add_node(
            PlanningNode(
                goal="submit_form",
                pre_conditions=["form_filled", "target_page_opened"],
                post_conditions=["submitted"],
            )
        )
        graph.add_resource(
            Resource(
                type="form_filled",
                value={"ok": True},
                status=ResourceStatus.CONSUMED,
            )
        )
        graph.add_resource(Resource(type="target_page_opened", value={"url": "x"}))

        self.assertFalse(graph.resolve_node("submit_form"))

    def test_resolve_node_raises_for_unknown_node(self):
        graph = TaskGraph()

        with self.assertRaises(KeyError):
            graph.resolve_node("unknown")


class TestNewDomainEntities(unittest.TestCase):
    def test_resource_pool_manages_resources(self):
        pool = ResourcePool()
        pool.add(Resource(type="CREDENTIAL", value={"user": "demo"}))

        self.assertTrue(pool.has("CREDENTIAL"))
        self.assertFalse(pool.has("TOKEN"))

    def test_planning_node_status_enum(self):
        node = PlanningNode(goal="login")
        self.assertEqual(node.status, PlanningStatus.PENDING)

    def test_state_and_navigation_entities(self):
        state = StateNode(ui_hash="hash1", url="https://example.com")
        edge = NavigationEdge(action_type="Click", target_locator="#submit")

        self.assertEqual(state.ui_hash, "hash1")
        self.assertEqual(edge.action_type, "Click")


if __name__ == "__main__":
    unittest.main()
