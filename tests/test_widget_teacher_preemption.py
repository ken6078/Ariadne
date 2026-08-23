"""The widget teacher must pre-empt the workflow-opportunity path.

A form whose remaining dependency is a non-text control needs that control
engaged BEFORE anything decides to commit the form — otherwise the commit fires
with the dependency still empty and the server-side code behind it never runs.
main.py has carried a pre-emption hook for this since react-select support, but
it only recognised `open_chooser`.

Measured consequence, from one instrumented run against a wizard whose first
page carries a D3 timeline: 7 visits, 5 of them taken by workflow opportunity,
`widget` engaged 0 times, `committed` 0 times. The later teacher call site
cannot compensate — it sits downstream of the path that consumed the step.
"""
import inspect
import re

from aiguide_standalone import main


def _preemption_block() -> str:
    src = inspect.getsource(main)
    start = src.find("Engage an unhandled custom widget")
    assert start > 0, "the pre-emption hook should still exist"
    # Wide enough to cover the comment block, the evidence gate and the call.
    return src[start: start + 2600]


class TestPreemptionCoversGraphicGrids:
    def test_graphic_region_select_can_preempt(self):
        assert "graphic_region_select" in _preemption_block(), (
            "a form whose only unhandled control is a graphic grid must be able to "
            "reach the teacher before workflow opportunity consumes the step"
        )

    def test_open_chooser_still_preempts(self):
        assert "open_chooser" in _preemption_block()

    def test_the_hook_runs_before_workflow_opportunity(self):
        src = inspect.getsource(main)
        hook = src.find("Engage an unhandled custom widget")
        opportunity = src.find("_maybe_run_workflow_opportunity(", hook)
        assert hook < opportunity, "pre-emption after the fact is not pre-emption"


class TestGraphicPreemptionNeedsEvidence:
    """The grid detector cannot tell a selectable timeline from a bar chart.

    Measured over one run: useful on 13 of 51 clicks. Giving that unconditional
    priority would trade a path that already commits for a 25% one, so the
    graphic recipe pre-empts only where a submit has already reached the server
    as nothing.
    """

    U = "http://localhost:3201/#/account/requests/absence-edit"

    def _ctx(self):
        from types import SimpleNamespace

        return SimpleNamespace(_workflow_funnel={}, runtime=SimpleNamespace())

    def test_no_evidence_no_preemption(self):
        from aiguide_standalone.core import workflow_funnel as wf

        ctx = self._ctx()
        wf.visit(ctx, self.U)
        wf.mark(ctx, self.U, "filled")
        assert main._route_submits_without_writing(ctx, self.U) is False

    def test_a_submit_that_wrote_nothing_is_evidence(self):
        from aiguide_standalone.core import workflow_funnel as wf

        ctx = self._ctx()
        wf.visit(ctx, self.U)
        wf.mark(ctx, self.U, "submitted")
        assert main._route_submits_without_writing(ctx, self.U) is True

    def test_a_route_that_already_commits_is_left_alone(self):
        from aiguide_standalone.core import workflow_funnel as wf

        ctx = self._ctx()
        wf.visit(ctx, self.U)
        wf.mark(ctx, self.U, "submitted")
        wf.mark(ctx, self.U, "committed")
        assert main._route_submits_without_writing(ctx, self.U) is False

    def test_an_unvisited_route_is_not_evidence(self):
        assert main._route_submits_without_writing(self._ctx(), self.U) is False

    def test_the_gate_is_wired_into_the_preemption_block(self):
        assert "_route_submits_without_writing" in _preemption_block()
