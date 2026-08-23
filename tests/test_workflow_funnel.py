"""The per-route workflow record, and the two ways it previously lied.

1. **It back-filled stages it never observed.** Marking a later stage counted
   every earlier one, so an ordinary form submit — no widget, no wizard —
   registered as `widget` and `advanced` too. The resulting "advanced=7,
   committed=0" read as "everything works except the last step" and sent an hour
   of debugging at the last step, which was fine.

2. **One name covered two different events.** "a submit produced no write" and
   "a wizard advanced" shared the stage `advanced`, so the table could not
   distinguish them. They now have separate names and separate call sites.

Plus the wiring: the first funnel run produced no file at all, because the dump
lived in a run-end branch that a normal timed run does not take.
"""
import json
from types import SimpleNamespace

from aiguide_standalone.core import workflow_funnel as wf

FORM = "http://localhost:3201/#/account/requests/absence-edit"
OTHER = "http://localhost:3201/#/admin/users"


def _ctx():
    return SimpleNamespace(_workflow_funnel={}, runtime=SimpleNamespace())


class TestStagesAreRecordedNotInferred:
    def test_a_later_stage_does_not_backfill_earlier_ones(self):
        ctx = _ctx()
        wf.visit(ctx, FORM)
        wf.mark(ctx, FORM, "submitted")
        row = wf.summary(ctx, min_visits=1)[0]
        assert row["submitted"] == 1
        assert row["filled"] == 0, "nothing observed a fill; it must not be counted"
        assert row["widget"] == 0
        assert row["clicked_advance"] == 0

    def test_a_plain_form_submit_never_looks_like_a_wizard(self):
        """The exact shape that produced the misleading advanced=7."""
        ctx = _ctx()
        for _ in range(7):
            wf.visit(ctx, FORM)
            wf.mark(ctx, FORM, "filled")
            wf.mark(ctx, FORM, "submitted")
        row = wf.summary(ctx)[0]
        assert row["submitted"] == 7 and row["clicked_advance"] == 0
        assert row["deepest"] == "submitted"

    def test_each_stage_counts_once_per_visit(self):
        ctx = _ctx()
        wf.visit(ctx, FORM)
        for _ in range(4):
            wf.mark(ctx, FORM, "filled")
        assert wf.summary(ctx, min_visits=1)[0]["filled"] == 1

    def test_a_new_visit_resets_the_per_visit_flags(self):
        ctx = _ctx()
        for _ in range(3):
            wf.visit(ctx, FORM)
            wf.mark(ctx, FORM, "filled")
        assert wf.summary(ctx)[0]["filled"] == 3


class TestSubmittedVersusAdvanced:
    def test_they_are_distinct_stages(self):
        assert "clicked_advance" in wf.STAGES and "submitted" in wf.STAGES

    def test_clicking_advance_does_not_imply_a_write(self):
        ctx = _ctx()
        wf.visit(ctx, FORM)
        wf.mark(ctx, FORM, "clicked_advance")
        row = wf.summary(ctx, min_visits=1)[0]
        assert row["clicked_advance"] == 1 and row["submitted"] == 0 and row["committed"] == 0

    def test_a_committed_write_is_its_own_stage(self):
        ctx = _ctx()
        wf.visit(ctx, FORM)
        wf.mark(ctx, FORM, "submitted")
        wf.mark(ctx, FORM, "committed")
        row = wf.summary(ctx, min_visits=1)[0]
        assert row["submitted"] == 1 and row["committed"] == 1


class TestReporting:
    def test_deepest_names_the_furthest_stage_anything_reached(self):
        ctx = _ctx()
        for i in range(5):
            wf.visit(ctx, FORM)
            wf.mark(ctx, FORM, "filled")
            if i < 2:
                wf.mark(ctx, FORM, "widget")
        assert wf.summary(ctx)[0]["deepest"] == "widget"

    def test_never_reached_lists_the_gaps(self):
        ctx = _ctx()
        for _ in range(3):
            wf.visit(ctx, FORM)
            wf.mark(ctx, FORM, "filled")
        row = wf.summary(ctx)[0]
        assert "committed" in row["never_reached"] and "reached" not in row["never_reached"]

    def test_pages_without_a_form_are_not_tracked(self):
        ctx = _ctx()
        wf.visit(ctx, OTHER, has_form=False)
        assert wf.summary(ctx, min_visits=1) == []

    def test_routes_group_across_ids(self):
        ctx = _ctx()
        for suffix in ("6a7f935c76ccf38c40afe032", "6a7fcc4c3c1184621bcdf58f"):
            wf.visit(ctx, f"{OTHER}/{suffix}")
        rows = wf.summary(ctx, min_visits=1)
        assert len(rows) == 1 and rows[0]["visits"] == 2


class TestPersistence:
    def test_dump_writes_the_rows(self, tmp_path):
        ctx = _ctx()
        for _ in range(3):
            wf.visit(ctx, FORM)
            wf.mark(ctx, FORM, "filled")
        path = wf.dump(ctx, str(tmp_path))
        assert path
        rows = json.loads(open(path).read())
        assert rows and rows[0]["route"].endswith("absence-edit")

    def test_empty_funnel_says_so_instead_of_failing_silently(self, tmp_path):
        ctx = _ctx()
        said = []
        assert wf.dump(ctx, str(tmp_path), log=lambda tag, msg: said.append(msg)) == ""
        assert said and "nothing to write" in said[0]


class TestRunEndWiring:
    def test_the_emergency_save_path_persists_the_funnel(self):
        """A normal timed run exits through the emergency-save branch."""
        import inspect

        from aiguide_standalone import main

        src = inspect.getsource(main)
        idx = src.find("Emergency chart images saved")
        assert idx > 0
        assert "workflow_funnel" in src[idx: idx + 1200], (
            "the dump must live in the branch a real run exits through; wiring it "
            "only into the other branch produced no file at all"
        )


class TestCallSites:
    def test_the_submit_gate_separates_submitted_from_committed(self):
        import inspect

        from aiguide_standalone.strategies import form_ops

        src = inspect.getsource(form_ops)
        assert '"submitted"' in src and '"committed"' in src
        assert '"committed" if writes else "advanced"' not in src, (
            "one name for two events is what made the table unreadable"
        )

    def test_the_advance_click_uses_its_own_stage(self):
        import inspect

        from aiguide_standalone.strategies import exploration

        assert '"clicked_advance"' in inspect.getsource(exploration._commit_after_widget_change)
