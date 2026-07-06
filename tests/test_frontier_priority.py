import time
import unittest
from types import SimpleNamespace

from aiguide_standalone.main import _frontier_priority_reason
from aiguide_standalone.strategies.exploration import _graph_frontier_priority_url


class FrontierPriorityPolicyTests(unittest.TestCase):
    def _ctx(self, **overrides):
        values = {
            "enable_frontier_priority_policy": True,
            "_current_step": 12,
            "_frontier_priority_cooldown_steps": 2,
            "_frontier_priority_last_step": -999,
            "_coverage_stall_count": 0,
            "_frontier_priority_stall_steps": 6,
            "_frontier_priority_early_seconds": 900,
            "_frontier_priority_early_steps": 80,
            "_run_start_time": time.time() - 60,
            "_has_authenticated": True,
        }
        values.update(overrides)
        return SimpleNamespace(**values)

    def test_early_window_prefers_frontier(self):
        ctx = self._ctx()
        page = SimpleNamespace(page_type="GENERIC_FORM", has_login_form=False)

        self.assertEqual(_frontier_priority_reason(ctx, page), "early_breadth")

    def test_auth_gate_is_not_skipped_by_early_breadth(self):
        ctx = self._ctx(_has_authenticated=False)
        page = SimpleNamespace(page_type="LOGIN_FORM", has_login_form=True)

        self.assertEqual(_frontier_priority_reason(ctx, page), "")

    def test_stall_escape_survives_early_window_end(self):
        ctx = self._ctx(
            _current_step=120,
            _coverage_stall_count=8,
            _run_start_time=time.time() - 4000,
        )
        page = SimpleNamespace(page_type="GENERIC_FORM", has_login_form=False)

        self.assertEqual(_frontier_priority_reason(ctx, page), "stall_escape")

    def test_cooldown_blocks_repeated_frontier_hops(self):
        ctx = self._ctx(_current_step=24, _frontier_priority_last_step=23)
        page = SimpleNamespace(page_type="CONTENT_PAGE", has_login_form=False)

        self.assertEqual(_frontier_priority_reason(ctx, page), "")

    def test_recent_followup_window_blocks_early_breadth_for_matching_family(self):
        ctx = self._ctx(
            _current_step=24,
            _frontier_followup_window={
                "target_url": "http://localhost:3201/#/account/requests",
                "target_family": "/account/requests",
                "until_step": 28,
                "reason": "role_cycle_preserved_target",
                "source": "role_blocked_frontier",
            },
        )
        page = SimpleNamespace(
            page_type="GENERIC_FORM",
            has_login_form=False,
            url="http://localhost:3201/#/account/requests/absence-edit",
        )

        self.assertEqual(_frontier_priority_reason(ctx, page), "")

    def test_recent_followup_window_does_not_block_other_families(self):
        ctx = self._ctx(
            _current_step=24,
            _frontier_followup_window={
                "target_url": "http://localhost:3201/#/account/requests",
                "target_family": "/account/requests",
                "until_step": 28,
                "reason": "role_cycle_preserved_target",
                "source": "role_blocked_frontier",
            },
        )
        page = SimpleNamespace(
            page_type="GENERIC_FORM",
            has_login_form=False,
            url="http://localhost:3201/#/admin/users",
        )

        self.assertEqual(_frontier_priority_reason(ctx, page), "early_breadth")

    def test_graph_plan_frontier_hint_is_usable_as_fallback(self):
        ctx = self._ctx(
            aut_url="http://localhost:3201/",
            _graph_plan_context_latest={
                "frontier_hints": [
                    {"url": "http://localhost:3201#/admin/invitations"},
                ],
            },
            _error_page_memory=set(),
            _visited_links=set(),
        )
        page = SimpleNamespace(url="http://localhost:3201/#/admin/users")

        self.assertEqual(
            _graph_frontier_priority_url(ctx, page),
            "http://localhost:3201/#/admin/invitations",
        )
        self.assertIsNone(_graph_frontier_priority_url(ctx, page))

    def test_graph_plan_frontier_hint_skips_visited_links(self):
        ctx = self._ctx(
            aut_url="http://localhost:3201/",
            _graph_plan_context_latest={
                "frontier_hints": [
                    {"url": "http://localhost:3201#/admin/invitations"},
                    {"url": "http://localhost:3201#/account/calendar"},
                ],
            },
            _error_page_memory=set(),
            _visited_links={"http://localhost:3201#/admin/invitations"},
        )
        page = SimpleNamespace(url="http://localhost:3201/#/admin/users")

        self.assertEqual(
            _graph_frontier_priority_url(ctx, page),
            "http://localhost:3201/#/account/calendar",
        )


class UnvisitedFamilyNoveltyBoostTests(unittest.TestCase):
    """Steer the frontier into never-entered route families instead of re-cycling a
    saturated leaf template (the Gadael /admin/users detail loop that capped coverage)."""

    def _ctx(self, **overrides):
        base = dict(
            enable_frontier_unvisited_family_boost=True,
            _frontier_unvisited_family_boost=3.0,
            _frontier_unvisited_family_config_bonus=1.5,
            _family_local_stats={"/admin/users": {"visits": 5.0}},
            _family_local_suppressed={},
        )
        base.update(overrides)
        return SimpleNamespace(**base)

    def test_saturated_visited_family_gets_no_boost(self):
        from aiguide_standalone.main import _frontier_unvisited_family_novelty_boost as boost
        ctx = self._ctx()
        self.assertEqual(
            boost(ctx, "http://localhost:3201/#/admin/users/6a4575e6e0e26b43d970d1a4"),
            0.0,
        )

    def test_unvisited_config_family_gets_base_plus_config_bonus(self):
        from aiguide_standalone.main import _frontier_unvisited_family_novelty_boost as boost
        ctx = self._ctx()
        for url in (
            "http://localhost:3201/#/admin/rights",
            "http://localhost:3201/#/admin/collections",
            "http://localhost:3201/#/admin/department-edit",
            "http://localhost:3201/#/admin/invitation-edit",
        ):
            self.assertAlmostEqual(boost(ctx, url), 4.5, msg=url)

    def test_unvisited_config_outranks_saturated_leaf(self):
        from aiguide_standalone.main import _frontier_unvisited_family_novelty_boost as boost
        ctx = self._ctx()
        cfg = boost(ctx, "http://localhost:3201/#/admin/rights")
        leaf = boost(ctx, "http://localhost:3201/#/admin/users/6a4575e6e0e26b43d970d1a4")
        self.assertGreater(cfg, leaf)

    def test_deny_and_disable_paths(self):
        from aiguide_standalone.main import _frontier_unvisited_family_novelty_boost as boost
        ctx = self._ctx()
        # logout-style routes are never boosted
        self.assertEqual(boost(ctx, "http://localhost:3201/#/logout"), 0.0)
        # suppressed families are respected
        ctx_sup = self._ctx(_family_local_suppressed={"/admin/rights": {"until_step": 999}})
        self.assertEqual(boost(ctx_sup, "http://localhost:3201/#/admin/rights"), 0.0)
        # global disable flag turns it off entirely
        ctx_off = self._ctx(enable_frontier_unvisited_family_boost=False)
        self.assertEqual(boost(ctx_off, "http://localhost:3201/#/admin/rights"), 0.0)


if __name__ == "__main__":
    unittest.main()
