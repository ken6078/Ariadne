"""Reaching controls whose outcome is a produced file rather than a saved record.

`_is_explicit_submit_candidate` asks whether a control's text looks like a
commit — submit, save, create, update, send. That question has no right answer
for an export button, so a button reading `action:generateExcel` matches nothing
and never enters the candidate list at all.

Measured across the three agilefant rounds of the n=3 campaign:

    #generateTree_generateExcel   perceived 31 / 39 / 54 times
                                  clicked    0 /  0 /  0 times
    ExportIterationBusinessImpl   276 statements, 1% covered

The whole export/report/chart group holds 1,447 statements at 23%, the second
largest never-executed block in that AUT, and gadael's admin/exports/* (0-2%)
and 4gaboards' boards/export.js (7%) have the same shape.

This is deliberately a FALLBACK. Adding these verbs to positive_hints would let
an Export button compete with Save for the submit slot on an ordinary form, and
losing a save to an export is a far worse trade than never exporting.
"""
from aiguide_standalone.strategies.form_ops import (
    _is_artifact_producing_candidate as artifact,
    _is_explicit_submit_candidate as submit,
)


def c(tag="button", type_="", text="", **kw):
    return {"tag": tag, "type": type_, "text": text, **kw}


class TestTheBlindSpot:
    def test_the_agilefant_export_button_was_not_a_submit_candidate(self):
        """The regression this exists to fix — 124 perceptions, 0 clicks."""
        btn = c(text="action:generateExcel", id="generateTree_generateExcel")
        assert submit(btn) is False
        assert artifact(btn) is True

    def test_common_export_wordings_are_recognised(self):
        for text in ("Export to Excel", "Download CSV", "Generate report",
                     "Timesheet export", "EXPORT"):
            assert artifact(c(text=text)) is True, text

    def test_it_reads_the_id_and_aria_label_too(self):
        assert artifact(c(text="", id="btn-export-all")) is True
        assert artifact(c(text="", aria_label="Download attachment")) is True


class TestItDoesNotStealTheSubmitSlot:
    def test_a_real_save_is_not_an_artifact_control(self):
        assert artifact(c(type_="submit", text="Save")) is False

    def test_ordinary_commits_stay_out(self):
        for text in ("Submit", "Create story", "Update", "Send", "Apply", "Next"):
            assert artifact(c(text=text)) is False, text

    def test_print_is_excluded(self):
        """window.print() opens a modal the driver cannot dismiss."""
        assert artifact(c(text="Print")) is False
        assert artifact(c(text="Print preview")) is False

    def test_non_clickable_tags_are_rejected(self):
        assert artifact(c(tag="div", text="Export")) is False
        assert artifact(c(tag="span", text="Download")) is False

    def test_a_text_input_named_export_is_not_a_control(self):
        """A field to type an export name is not a button."""
        assert artifact(c(tag="input", type_="text", text="", name="exportName")) is False

    def test_an_input_button_is_accepted(self):
        assert artifact(c(tag="input", type_="button", value="Export")) is True


class TestWiring:
    def _source(self):
        import inspect

        from aiguide_standalone.strategies import form_ops

        src = inspect.getsource(form_ops)
        i = src.index("explicit_submit_candidates = [")
        return src[i: i + 1400]

    def test_the_fallback_runs_only_when_no_commit_control_exists(self):
        src = self._source()
        guard = src.index("if not explicit_submit_candidates:")
        use = src.index("_is_artifact_producing_candidate", guard)
        assert guard < use, "the artifact search must be gated on finding no submit"

    def test_the_fallback_feeds_the_same_matcher(self):
        src = self._source()
        assert src.index("_is_artifact_producing_candidate") < src.index("best_match")


class TestItIsScoredAsExportNotSubmit:
    """The half that made the first attempt inert.

    Feeding artifact controls to a SUBMIT-semantic matcher cannot work: they
    match none of SUBMIT's hints (submit, save, confirm, next, ...) and are
    frequently anchors, which take a -2 link penalty. Score lands at or below
    zero and best_match returns None however good the candidate is. Measured in
    a 30-minute agilefant run: the fallback fired 15 times and produced 0 clicks,
    after which control fell through to clicking the first button on the page.
    """

    def _matcher(self):
        from aiguide_standalone.agent_framework.fuzzy_matcher import FuzzyMatcher

        return FuzzyMatcher()

    def test_export_anchors_are_unreachable_under_the_submit_target(self):
        anchors = [{"selector": "a.x", "tag": "a", "text": "Database export", "score": "0"}]
        assert self._matcher().best_match(anchors, semantic_targets=["SUBMIT"]) is None

    def test_export_anchors_are_reachable_under_the_export_target(self):
        anchors = [{"selector": "a.x", "tag": "a", "text": "Database export", "score": "0"}]
        m = self._matcher().best_match(anchors, semantic_targets=["EXPORT"])
        assert m is not None and m.selector == "a.x"

    def test_the_export_button_outranks_an_unrelated_one(self):
        cands = [
            {"selector": "#noise", "tag": "button", "text": "", "score": "0"},
            {"selector": "#generateTree_generateExcel", "tag": "button",
             "text": "Excel", "name": "action:generateExcel", "score": "0"},
        ]
        m = self._matcher().best_match(cands, semantic_targets=["EXPORT"])
        assert m.selector == "#generateTree_generateExcel"

    def test_a_save_button_does_not_win_the_export_target(self):
        cands = [{"selector": "#save", "tag": "button", "text": "Save", "score": "0"},
                 {"selector": "#exp", "tag": "button", "text": "Export CSV", "score": "0"}]
        assert self._matcher().best_match(cands, semantic_targets=["EXPORT"]).selector == "#exp"

    def test_submit_scoring_is_unchanged(self):
        """The ordinary path must behave exactly as before."""
        cands = [{"selector": "#save", "tag": "button", "text": "Save", "score": "0"},
                 {"selector": "#link", "tag": "a", "text": "Save", "score": "0"}]
        assert self._matcher().best_match(cands, semantic_targets=["SUBMIT"]).selector == "#save"

    def test_the_fallback_switches_the_match_target(self):
        import inspect

        from aiguide_standalone.strategies import form_ops

        src = inspect.getsource(form_ops)
        i = src.index("match_target = \"SUBMIT\"")
        window = src[i: i + 1600]
        assert "match_target = \"EXPORT\"" in window
        assert "semantic_targets=[match_target]" in window, (
            "the artifact branch must reach the matcher through the switched "
            "target, not a hard-coded SUBMIT"
        )
