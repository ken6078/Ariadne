"""Ranking rules for selectable graphic grids (timelines, calendars, gantt…).

`graphic_region_select` finds every repeated shape group in an SVG and probes
them in order. Order matters far more than it looks: the interaction is
committed afterwards by clicking the page's Continue/Save button, so probing the
WRONG group first advances a wizard before anything has been selected — the
selection is then lost and the workflow can never complete.

Each key below was earned by a wrong pick observed on a real D3 timeline:

    classed  the full-height day columns (29x250, no class) are the largest
             thing on screen and mean nothing — they are the backdrop.
    area     among styled grids, a thin strip is an axis/ruler/legend; ranking
             by count put a 78-cell day-label ruler (30x20) ahead of the 44
             selectable time blocks (29x77).
    count    a 4-cell selection overlay is exactly the size of the blocks it
             covers, but is not the thing to click.
"""
import re

from aiguide_standalone.strategies.exploration import (
    _GRAPHIC_GRID_PROBE,
    _WIZARD_ADVANCE_RE,
    _WORKFLOW_COMMIT_RE,
    _WORKFLOW_NEGATIVE_RE,
)


def _rank(groups):
    """Mirror of the probe's sort, applied to already-extracted groups."""
    return sorted(
        groups,
        key=lambda g: (-int(bool(g["classed"])), -g["area"], -g["count"]),
    )


# The four groups a real Gadael absence timeline renders.
_BACKDROP = {"key": "rect||6|50", "classed": False, "area": 7250, "count": 78}
_RULER = {"key": "rect|timelineday|6|4", "classed": True, "area": 600, "count": 78}
_BLOCKS = {"key": "rect|workingtime workingtime-item|6|15", "classed": True, "area": 2233, "count": 44}
_OVERLAY = {"key": "rect|selection|6|15", "classed": True, "area": 2233, "count": 4}


class TestRankingOrder:
    def test_selectable_blocks_win_over_everything_else(self):
        order = _rank([_BACKDROP, _RULER, _BLOCKS, _OVERLAY])
        assert order[0] is _BLOCKS

    def test_unclassed_backdrop_ranks_last_despite_largest_area(self):
        order = _rank([_BACKDROP, _BLOCKS])
        assert order[0] is _BLOCKS, "area alone would have chosen the 7250px backdrop"

    def test_large_blocks_beat_a_denser_thin_ruler(self):
        order = _rank([_RULER, _BLOCKS])
        assert order[0] is _BLOCKS, "count alone would have chosen the 78-cell ruler"

    def test_count_breaks_the_equal_area_tie(self):
        order = _rank([_OVERLAY, _BLOCKS])
        assert order[0] is _BLOCKS


class TestProbeShape:
    def test_probe_reports_the_keys_the_ranking_needs(self):
        for field in ("classed", "area", "count", "cells"):
            assert field in _GRAPHIC_GRID_PROBE, field

    def test_probe_sorts_by_classed_then_area_then_count(self):
        assert re.search(
            r"b\.classed\s*-\s*a\.classed.*b\.area\s*-\s*a\.area.*b\.count\s*-\s*a\.count",
            _GRAPHIC_GRID_PROBE,
            re.S,
        ), "ranking keys must stay in the order classed → area → count"


class TestWizardAdvanceIsACommit:
    """A graphic selection lives in the widget's scope until a button commits it."""

    def _accepted(self, text):
        if _WORKFLOW_NEGATIVE_RE.search(text):
            return False
        return bool(_WORKFLOW_COMMIT_RE.search(text) or _WIZARD_ADVANCE_RE.search(text))

    def test_wizard_advance_verbs_commit(self):
        for text in ("Continue", "Next", "Proceed", "Forward"):
            assert self._accepted(text) is True, text

    def test_save_verbs_still_commit(self):
        for text in ("Save", "Submit", "Confirm", "Apply"):
            assert self._accepted(text) is True, text

    def test_negative_actions_never_commit(self):
        for text in ("Cancel", "Back", "Close", "Delete", "Toggle navigation"):
            assert self._accepted(text) is False, text

    def test_advance_verbs_stay_out_of_the_global_commit_regex(self):
        # _WORKFLOW_COMMIT_RE also scores frontier affordances, where a
        # pagination "Next page" must not read as a commit.
        assert _WORKFLOW_COMMIT_RE.search("Next page") is None
        assert _WORKFLOW_COMMIT_RE.search("Continue") is None
