"""Tests for:
1. StateNode saturation tracking (success_captured, individual_isp_complete,
   causal_isp_complete, is_completed_stable)
2. Saturation field serialization roundtrip
3. SyntheticDataGenerator Layered Causal Inference Protocol
   - causal_stage1_perception
   - causal_stage2_constraints
   - causal_stage3_adversarial
"""

import json
import tempfile
import unittest
from pathlib import Path

from agent_framework import (
    DirectedGraph,
    NavigationEdge,
    StateNode,
    SyntheticDataGenerator,
)


# ─── 1. StateNode saturation tracking ────────────────────────────────────────


class TestSaturationTracking(unittest.TestCase):
    """is_completed_stable requires all three flags to be True."""

    def test_default_flags_are_false(self):
        node = StateNode(ui_hash="h1", url="https://app/form")
        self.assertFalse(node.success_captured)
        self.assertFalse(node.individual_isp_complete)
        self.assertFalse(node.causal_isp_complete)
        self.assertFalse(node.is_completed_stable)

    def test_only_success_captured(self):
        node = StateNode(ui_hash="h1", url="https://app/form")
        node.success_captured = True
        self.assertFalse(node.is_completed_stable)

    def test_only_individual_isp(self):
        node = StateNode(ui_hash="h1", url="https://app/form")
        node.individual_isp_complete = True
        self.assertFalse(node.is_completed_stable)

    def test_only_causal_isp(self):
        node = StateNode(ui_hash="h1", url="https://app/form")
        node.causal_isp_complete = True
        self.assertFalse(node.is_completed_stable)

    def test_two_of_three(self):
        node = StateNode(ui_hash="h1", url="https://app/form")
        node.success_captured = True
        node.individual_isp_complete = True
        self.assertFalse(node.is_completed_stable)

    def test_all_three_true(self):
        node = StateNode(ui_hash="h1", url="https://app/form")
        node.success_captured = True
        node.individual_isp_complete = True
        node.causal_isp_complete = True
        self.assertTrue(node.is_completed_stable)


# ─── 2. Serialization roundtrip for saturation fields ────────────────────────


class TestSaturationSerialization(unittest.TestCase):
    """save_to_file / load_from_file must preserve saturation booleans."""

    def _roundtrip(self, **flags):
        """Create a graph with one node having *flags*, save, reload."""
        graph = DirectedGraph()
        node = StateNode(ui_hash="node1", url="https://app/form")
        for k, v in flags.items():
            setattr(node, k, v)
        graph.add_state(node)

        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "graph.json"
            graph.save_to_file(str(path))
            loaded = DirectedGraph.load_from_file(str(path))

        return loaded.states["node1"]

    def test_all_false_roundtrip(self):
        n = self._roundtrip()
        self.assertFalse(n.success_captured)
        self.assertFalse(n.individual_isp_complete)
        self.assertFalse(n.causal_isp_complete)

    def test_all_true_roundtrip(self):
        n = self._roundtrip(
            success_captured=True,
            individual_isp_complete=True,
            causal_isp_complete=True,
        )
        self.assertTrue(n.success_captured)
        self.assertTrue(n.individual_isp_complete)
        self.assertTrue(n.causal_isp_complete)
        self.assertTrue(n.is_completed_stable)

    def test_mixed_flags_roundtrip(self):
        n = self._roundtrip(
            success_captured=True,
            individual_isp_complete=False,
            causal_isp_complete=True,
        )
        self.assertTrue(n.success_captured)
        self.assertFalse(n.individual_isp_complete)
        self.assertTrue(n.causal_isp_complete)
        self.assertFalse(n.is_completed_stable)


# ─── 3. Layered Causal Inference — Stage 1: Relational Perception ────────────


class TestCausalStage1(unittest.TestCase):
    """causal_stage1_perception should detect semantic field pairs."""

    def setUp(self):
        self.gen = SyntheticDataGenerator()

    def test_start_end_date_pair(self):
        pairs = self.gen.causal_stage1_perception(["END_DATE", "NAME", "START_DATE"])
        pair_sets = [frozenset(p) for p in pairs]
        self.assertIn(frozenset(("START_DATE", "END_DATE")), pair_sets)

    def test_password_confirm_pair(self):
        pairs = self.gen.causal_stage1_perception(
            ["CONFIRM_PASSWORD", "EMAIL", "PASSWORD"]
        )
        pair_sets = [frozenset(p) for p in pairs]
        self.assertIn(frozenset(("PASSWORD", "CONFIRM_PASSWORD")), pair_sets)

    def test_no_pairs_for_unrelated_fields(self):
        pairs = self.gen.causal_stage1_perception(["NAME", "EMAIL", "PHONE"])
        self.assertEqual(pairs, [])

    def test_single_field_returns_empty(self):
        pairs = self.gen.causal_stage1_perception(["NAME"])
        self.assertEqual(pairs, [])

    def test_empty_returns_empty(self):
        pairs = self.gen.causal_stage1_perception([])
        self.assertEqual(pairs, [])

    def test_min_max_pair_via_keywords(self):
        pairs = self.gen.causal_stage1_perception(["MIN_PRICE", "MAX_PRICE"])
        self.assertTrue(len(pairs) >= 1, f"Expected at least one pair, got {pairs}")


# ─── 4. Layered Causal Inference — Stage 2: Constraint Modeling ──────────────


class TestCausalStage2(unittest.TestCase):
    """causal_stage2_constraints should assign correct constraint types."""

    def setUp(self):
        self.gen = SyntheticDataGenerator()

    def test_temporal_order_for_date_pair(self):
        constraints = self.gen.causal_stage2_constraints(
            [("START_DATE", "END_DATE")]
        )
        self.assertEqual(len(constraints), 1)
        self.assertEqual(constraints[0]["constraint_type"], "temporal_order")

    def test_equality_for_password_pair(self):
        constraints = self.gen.causal_stage2_constraints(
            [("PASSWORD", "CONFIRM_PASSWORD")]
        )
        self.assertEqual(len(constraints), 1)
        self.assertEqual(constraints[0]["constraint_type"], "equality")

    def test_unknown_for_unrecognized_pair(self):
        constraints = self.gen.causal_stage2_constraints(
            [("FOO", "BAR")]
        )
        self.assertEqual(len(constraints), 1)
        self.assertEqual(constraints[0]["constraint_type"], "unknown")

    def test_multiple_pairs(self):
        constraints = self.gen.causal_stage2_constraints(
            [("START_DATE", "END_DATE"), ("PASSWORD", "CONFIRM_PASSWORD")]
        )
        self.assertEqual(len(constraints), 2)
        types = {c["constraint_type"] for c in constraints}
        self.assertIn("temporal_order", types)
        self.assertIn("equality", types)


# ─── 5. Layered Causal Inference — Stage 3: Adversarial ISP Generation ───────


class TestCausalStage3(unittest.TestCase):
    """causal_stage3_adversarial should generate combos that violate constraints."""

    def setUp(self):
        self.gen = SyntheticDataGenerator()

    def test_temporal_order_generates_date_swap(self):
        constraints = [
            {
                "field_a": "START_DATE",
                "field_b": "END_DATE",
                "constraint_type": "temporal_order",
                "description": "START_DATE must be before END_DATE",
            }
        ]
        payload = {"START_DATE": "2025-01-01", "END_DATE": "2025-12-31", "NAME": "Alice"}
        combos = self.gen.causal_stage3_adversarial(constraints, payload)
        self.assertTrue(len(combos) >= 1, f"Expected adversarial combos, got {combos}")
        # Every combo should have _isp_tier and _causal_constraint
        for c in combos:
            self.assertEqual(c.get("_isp_tier"), "logic")
            self.assertIn("_causal_constraint", c)

    def test_equality_generates_mismatch(self):
        constraints = [
            {
                "field_a": "PASSWORD",
                "field_b": "CONFIRM_PASSWORD",
                "constraint_type": "equality",
                "description": "PASSWORD must equal CONFIRM_PASSWORD",
            }
        ]
        payload = {"PASSWORD": "Secret123!", "CONFIRM_PASSWORD": "Secret123!", "EMAIL": "a@b.c"}
        combos = self.gen.causal_stage3_adversarial(constraints, payload)
        self.assertTrue(len(combos) >= 1)
        # At least one combo should have mismatched passwords
        has_mismatch = any(
            c.get("PASSWORD") != c.get("CONFIRM_PASSWORD")
            for c in combos
            if "PASSWORD" in c and "CONFIRM_PASSWORD" in c
        )
        self.assertTrue(has_mismatch, f"Expected password mismatch combo, got {combos}")

    def test_unknown_constraint_generates_something(self):
        constraints = [
            {
                "field_a": "FOO",
                "field_b": "BAR",
                "constraint_type": "unknown",
                "description": "FOO and BAR have an unknown relationship",
            }
        ]
        payload = {"FOO": "val1", "BAR": "val2"}
        combos = self.gen.causal_stage3_adversarial(constraints, payload)
        # Unknown may or may not generate combos — that's OK
        for c in combos:
            self.assertEqual(c.get("_isp_tier"), "logic")

    def test_empty_constraints_returns_empty(self):
        combos = self.gen.causal_stage3_adversarial([], {"X": "1"})
        self.assertEqual(combos, [])

    def test_missing_field_in_payload_skips_gracefully(self):
        constraints = [
            {
                "field_a": "START_DATE",
                "field_b": "END_DATE",
                "constraint_type": "temporal_order",
                "description": "START_DATE < END_DATE",
            }
        ]
        payload = {"NAME": "Alice"}  # no START_DATE or END_DATE
        combos = self.gen.causal_stage3_adversarial(constraints, payload)
        # Should not crash, may return empty
        self.assertIsInstance(combos, list)


class TestCausalEndToEnd(unittest.TestCase):
    """Integration: Stage 1 → 2 → 3 pipeline."""

    def test_full_pipeline_date_fields(self):
        gen = SyntheticDataGenerator()
        roles = ["EMAIL", "END_DATE", "NAME", "START_DATE"]
        payload = {
            "START_DATE": "2025-06-01",
            "END_DATE": "2025-06-15",
            "NAME": "Bob",
            "EMAIL": "bob@test.com",
        }

        pairs = gen.causal_stage1_perception(roles)
        self.assertTrue(len(pairs) >= 1)

        constraints = gen.causal_stage2_constraints(pairs)
        self.assertTrue(len(constraints) >= 1)

        combos = gen.causal_stage3_adversarial(constraints, payload)
        self.assertTrue(len(combos) >= 1)
        # All combos tagged
        for c in combos:
            self.assertEqual(c["_isp_tier"], "logic")
            self.assertIn("_causal_constraint", c)


if __name__ == "__main__":
    unittest.main()
