"""Pressing every action a form offers, not just the first one in the DOM.

Both submit paths resolved a form's button with `query_selector`, which returns
the FIRST match. A form offering several actions therefore had exactly one of
them pressed — on every visit, for the whole run, with no mechanism that could
ever reach the others.

Agilefant's timesheet form is the clean case. It carries an `input[type=submit]`
that renders the report and `#generateTree_generateExcel` that exports it:

    round 1   generateExcel perceived 31x, clicked 0x
    round 2   generateExcel perceived 39x, clicked 0x
    round 3   generateExcel perceived 54x, clicked 0x

Of 58 clicks in a 464-step round, all were the same form-context submit.

The coverage payoff was then measured rather than assumed, and there is none:
scripts/verify_form_action_rotation.py shows rotation does reach the button and
does download a real agilefantTimesheet.xls, but the export adds +0 statements
where the report button beside it adds +18 — same code path. It was also the
only multi-action form in the application. So these tests pin down a structural
defect in how forms are driven; they do not underwrite a coverage claim.

Two properties are deliberate:

1. **Index 0 on first contact.** Single-action forms behave exactly as before,
   and a form's primary Save is still the first thing tried. Only repeat visits
   rotate — and these pages are revisited 8-39 times a round.

2. **Destructive controls are excluded.** Rotating onto Cancel would discard the
   filled form; onto Delete, worse. The existing negative word list decides.
"""
from types import SimpleNamespace

import pytest

from aiguide_standalone.strategies.form_ops import (
    _describe_action_button,
    _form_action_buttons,
    _pick_rotating_form_action,
)


class FakeButton:
    def __init__(self, ident="", value="", text="", visible=True):
        self._attrs = {"id": ident, "value": value, "name": "", "aria-label": ""}
        self._text = text
        self._visible = visible

    def is_visible(self):
        return self._visible

    def inner_text(self):
        return self._text

    def get_attribute(self, name):
        return self._attrs.get(name, "")


class FakeForm:
    """Answers each selector with the buttons declared for it, like the DOM."""

    def __init__(self, by_selector):
        self._by_selector = by_selector

    def query_selector_all(self, sel):
        return list(self._by_selector.get(sel, []))


SUBMIT = "input[type='submit']"
BUTTON = "button:not([type])"
TYPED = "button[type='submit']"


def _ctx():
    return SimpleNamespace(runtime=SimpleNamespace(browser=SimpleNamespace()))


class TestCollectingTheActions:
    def test_every_visible_action_is_collected(self):
        save, export = FakeButton(value="Save"), FakeButton(ident="generateTree_generateExcel")
        form = FakeForm({SUBMIT: [save], BUTTON: [export]})
        assert _form_action_buttons(form) == [save, export]

    def test_invisible_controls_are_skipped(self):
        shown, hidden = FakeButton(value="Save"), FakeButton(value="Export", visible=False)
        assert _form_action_buttons(FakeForm({SUBMIT: [shown, hidden]})) == [shown]

    def test_destructive_controls_are_excluded(self):
        save = FakeButton(value="Save")
        form = FakeForm({SUBMIT: [save],
                         BUTTON: [FakeButton(value="Cancel"), FakeButton(text="Delete"),
                                  FakeButton(value="Reset")]})
        assert _form_action_buttons(form) == [save], (
            "rotating onto Cancel throws the filled form away"
        )

    def test_overlapping_selectors_do_not_duplicate(self):
        """A <button type=submit> matches two of the selectors."""
        btn = FakeButton(value="Save")
        assert _form_action_buttons(FakeForm({TYPED: [btn], SUBMIT: [btn]})) == [btn]

    def test_a_form_with_no_actions_yields_nothing(self):
        assert _form_action_buttons(FakeForm({})) == []

    def test_a_broken_element_does_not_raise(self):
        class Exploding:
            def query_selector_all(self, sel):
                raise RuntimeError("detached")

        assert _form_action_buttons(Exploding()) == []


class TestRotation:
    def _form(self):
        return FakeForm({
            SUBMIT: [FakeButton(value="Generate report")],
            BUTTON: [FakeButton(ident="generateTree_generateExcel"),
                     FakeButton(ident="generatePdf")],
        })

    def test_the_first_visit_takes_the_primary_action(self):
        _, label, idx, total = _pick_rotating_form_action(_ctx(), self._form(), "/timesheet")
        assert (label, idx, total) == ("Generate report", 0, 3)

    def test_repeat_visits_reach_every_action(self):
        ctx, form = _ctx(), self._form()
        seen = [_pick_rotating_form_action(ctx, form, "/timesheet")[1] for _ in range(3)]
        assert seen == ["Generate report", "generateTree_generateExcel", "generatePdf"]

    def test_rotation_wraps(self):
        ctx, form = _ctx(), self._form()
        labels = [_pick_rotating_form_action(ctx, form, "/timesheet")[1] for _ in range(7)]
        assert labels[:3] == labels[3:6]

    def test_a_single_action_form_is_unchanged(self):
        ctx = _ctx()
        form = FakeForm({SUBMIT: [FakeButton(value="Save")]})
        for _ in range(5):
            _, label, idx, total = _pick_rotating_form_action(ctx, form, "/settings")
            assert (label, idx, total) == ("Save", 0, 1)

    def test_two_routes_rotate_independently(self):
        ctx = _ctx()
        _pick_rotating_form_action(ctx, self._form(), "/timesheet")
        _, label, _, _ = _pick_rotating_form_action(ctx, self._form(), "/other")
        assert label == "Generate report", "a visit elsewhere must not advance this form"

    def test_two_forms_on_one_route_rotate_independently(self):
        ctx = _ctx()
        search = FakeForm({SUBMIT: [FakeButton(value="Search")]})
        _pick_rotating_form_action(ctx, self._form(), "/timesheet")
        _, label, _, _ = _pick_rotating_form_action(ctx, search, "/timesheet")
        assert label == "Search"

    def test_no_actions_returns_empty(self):
        assert _pick_rotating_form_action(_ctx(), FakeForm({}), "/x") == (None, "", 0, 0)

    def test_the_kill_switch_pins_the_primary(self, monkeypatch):
        monkeypatch.setenv("DISABLE_FORM_ACTION_ROTATION", "1")
        ctx, form = _ctx(), self._form()
        labels = [_pick_rotating_form_action(ctx, form, "/timesheet")[1] for _ in range(4)]
        assert labels == ["Generate report"] * 4


class TestLabelling:
    def test_the_id_is_preferred(self):
        assert _describe_action_button(FakeButton(ident="generateExcel", value="x")) == "generateExcel"

    def test_the_value_is_used_when_there_is_no_id(self):
        assert _describe_action_button(FakeButton(value="Save changes")) == "Save changes"

    def test_the_text_is_the_last_resort(self):
        assert _describe_action_button(FakeButton(text="Export")) == "Export"

    def test_an_unlabelled_button_is_still_described(self):
        assert _describe_action_button(FakeButton()) == "?"


class TestWiring:
    def _submit_source(self):
        import inspect

        from aiguide_standalone.strategies import form_ops

        return inspect.getsource(form_ops), form_ops

    def test_every_submit_path_rotates(self):
        """Container-bound, form-context and the page-level fallback. Leaving any
        one of them on first-match keeps the export button unreachable through
        whichever path that page happens to take."""
        src, _ = self._submit_source()
        assert src.count("_pick_rotating_form_action(") >= 4    # 1 definition + 3 uses

    def test_no_submit_path_still_takes_only_the_first_match(self):
        src, form_ops = self._submit_source()
        assert "query_selector(btn_sel)" not in src, (
            "a first-match lookup over the submit selectors is the defect itself"
        )

    def test_the_page_level_fallback_evaluates_its_own_submit(self):
        """It used to return True without calling the write-effect gate, so its
        clicks were invisible to the silent-no-op check and never reached the
        funnel as `submitted`."""
        src, _ = self._submit_source()
        start = src.index('click SUBMIT (Playwright fallback)')
        assert "_record_submit_write_effect(ctx)" in src[start: start + 1200]
