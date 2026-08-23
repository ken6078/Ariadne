"""Preserving values the application computed, on routes whose submits do not write.

Some form fields are not blanks to fill but results the application derived from
earlier input — a distribution quantity, a total, a balance. The agent's default
is "a field exists, so fill it", which overwrites the computation and invalidates
the form. Observed end to end on a leave wizard:

    fill NUMBER -> #ar6a80df6cc48736f5cb8b9c70 (source=llm)
    click form-context SUBMIT
    Submit produced no write side-effect (candidate silent no-op)

Filling the pre-computed quantity flipped the form back to incomplete and
disabled its own Save, so the submit reached the server as nothing.

The rule is deliberately NOT "never overwrite a prefilled value": plenty of
prefilled values should be replaced — a select's placeholder, a default date
range, a boundary value under test. Instead it is gated on evidence, so only a
route that has already submitted without writing preserves what it finds.
"""
from types import SimpleNamespace

from aiguide_standalone.core import workflow_funnel as wf
from aiguide_standalone.strategies.form_ops import _route_submits_without_writing_local as gate

FORM = "http://localhost:3201/#/account/requests/absence-edit"


def _ctx():
    return SimpleNamespace(_workflow_funnel={}, runtime=SimpleNamespace())


class TestTheGate:
    def test_an_untouched_route_fills_normally(self):
        assert gate(_ctx(), FORM) is False

    def test_filling_without_submitting_is_not_evidence(self):
        ctx = _ctx()
        wf.visit(ctx, FORM)
        wf.mark(ctx, FORM, "filled")
        assert gate(ctx, FORM) is False

    def test_a_submit_that_wrote_nothing_turns_preservation_on(self):
        ctx = _ctx()
        wf.visit(ctx, FORM)
        wf.mark(ctx, FORM, "submitted")
        assert gate(ctx, FORM) is True

    def test_a_route_that_writes_is_left_alone(self):
        """The common case must keep overwriting placeholders and defaults."""
        ctx = _ctx()
        wf.visit(ctx, FORM)
        wf.mark(ctx, FORM, "submitted")
        wf.mark(ctx, FORM, "committed")
        assert gate(ctx, FORM) is False

    def test_it_is_per_route(self):
        ctx = _ctx()
        wf.visit(ctx, FORM)
        wf.mark(ctx, FORM, "submitted")
        assert gate(ctx, FORM) is True
        assert gate(ctx, "http://localhost:3201/#/admin/users") is False

    def test_an_empty_url_is_safe(self):
        assert gate(_ctx(), "") is False

    def test_a_missing_funnel_is_safe(self):
        assert gate(SimpleNamespace(), FORM) is False


class TestWiring:
    def test_the_fill_loop_consults_the_gate(self):
        import inspect

        from aiguide_standalone.strategies import form_ops

        src = inspect.getsource(form_ops._fill_form_fields)
        assert "_preserve_prefilled_on_route" in src
        # and the check must come before a value is chosen, not after
        gate_at = src.find("if _preserve_prefilled_on_route:")
        value_at = src.find('source = "synthetic"', gate_at)
        assert 0 < gate_at < value_at, "preserving after choosing a value preserves nothing"

    def test_preservation_reads_the_live_value(self):
        import inspect

        from aiguide_standalone.strategies import form_ops

        src = inspect.getsource(form_ops._fill_form_fields)
        idx = src.find("if _preserve_prefilled_on_route:")
        assert "input_value" in src[idx: idx + 600], (
            "the decision needs the field's CURRENT value; a blank field on a "
            "failing route must still be filled"
        )
