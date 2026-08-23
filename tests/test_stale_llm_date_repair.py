"""Repairing LLM-supplied dates that fall in the past.

An LLM answers date questions from its training data, so it fills a scheduling
form with "2023-11-01" — years before the run. Everything downstream looks
healthy: the field accepts the value, the date widget renders, a period is
selected, the wizard advances. The server then rejects the request, and the only
visible symptom is coverage that never reaches the write path.

The per-route funnel made it measurable: 20 visits to Gadael's leave form
reached `advanced` seven times and `committed` zero times. Five earlier repair
attempts had each guessed at a different upstream stage; the distribution showed
every upstream stage was fine.

The rule needs no list of "future-ish" fields: the deterministic generator
already encodes each role's semantics, so a past LLM value is overridden only
when the generator itself yields a future date.
"""
import datetime
from types import SimpleNamespace

from aiguide_standalone.agent_framework.resource_injector import SyntheticDataGenerator
from aiguide_standalone.strategies.form_ops import _repair_stale_llm_date


def _ctx():
    return SimpleNamespace(generator=SyntheticDataGenerator())


def _future(days=30):
    return (datetime.date.today() + datetime.timedelta(days=days)).strftime("%Y-%m-%d")


class TestRepair:
    def test_a_past_scheduling_date_is_replaced(self):
        assert _repair_stale_llm_date(_ctx(), "START_DATE", "2023-11-01")

    def test_the_replacement_is_not_in_the_past(self):
        out = _repair_stale_llm_date(_ctx(), "START_DATE", "2023-11-01")
        y, m, d = (int(x) for x in out.split("-"))
        assert datetime.date(y, m, d) >= datetime.date.today()

    def test_both_ends_of_a_range_are_repaired(self):
        for role in ("START_DATE", "END_DATE"):
            assert _repair_stale_llm_date(_ctx(), role, "2023-11-05"), role


class TestLeaveAlone:
    def test_a_future_date_is_kept(self):
        assert _repair_stale_llm_date(_ctx(), "START_DATE", _future()) == ""

    def test_todays_date_is_kept(self):
        today = datetime.date.today().strftime("%Y-%m-%d")
        assert _repair_stale_llm_date(_ctx(), "START_DATE", today) == ""

    def test_a_non_date_is_kept(self):
        for value in ("not-a-date", "", "next tuesday", "99/99/9999"):
            assert _repair_stale_llm_date(_ctx(), "START_DATE", value) == "", value

    def test_past_semantic_roles_are_untouched(self):
        """A birth date is legitimately in the past; its generator says so."""
        assert _repair_stale_llm_date(_ctx(), "BIRTH_DATE", "1990-05-20") == ""

    def test_no_generator_means_no_repair(self):
        ctx = SimpleNamespace(generator=None)
        assert _repair_stale_llm_date(ctx, "START_DATE", "2023-11-01") == ""

    def test_a_broken_generator_does_not_break_filling(self):
        class Boom:
            def generate(self, role):
                raise RuntimeError("nope")

        assert _repair_stale_llm_date(SimpleNamespace(generator=Boom()), "START_DATE", "2023-11-01") == ""


class TestGeneratorContract:
    """The repair leans on these; if they change, the rule silently stops working."""

    def test_scheduling_roles_generate_future_dates(self):
        gen = SyntheticDataGenerator()
        today = datetime.date.today()
        for role in ("START_DATE", "END_DATE", "DATE"):
            value = gen.generate(role)
            y, m, d = (int(x) for x in value.split("-"))
            assert datetime.date(y, m, d) >= today, f"{role} -> {value}"
