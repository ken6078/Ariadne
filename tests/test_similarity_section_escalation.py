"""Section-level escalation for the similarity route throttle.

A per-family cooldown only moves a stuck run next door. An admin area rendering
/admin/users, /admin/users/:token and /admin/user-edit offers three families to
rotate through, so every individual cooldown can look like it is working while
the run spends its whole budget in one section: one 60-minute Gadael run visited
that section 742 times and opened the create form once.

Escalating to the section is the application-agnostic replacement for the
hand-written "escape this app's admin CRUD" routes that used to paper over it.
"""
from types import SimpleNamespace

from aiguide_standalone.main import (
    _get_similarity_route_cooldown,
    _maybe_escalate_similarity_section_cooldown,
    _similarity_route_family_key,
    _similarity_route_section_key,
)

ADMIN_USERS = "http://localhost:3201/#/admin/users"
ADMIN_USER_TOKEN = "http://localhost:3201/#/admin/users/6a7f93"
ADMIN_USER_EDIT = "http://localhost:3201/#/admin/user-edit"
ACCOUNT_ABSENCE = "http://localhost:3201/#/account/requests/absence-edit"


def _ctx(step=100):
    return SimpleNamespace(
        enable_similarity_route_throttling=True,
        _current_step=step,
        _similarity_route_cooldowns={},
        _similarity_route_streaks={},
        _similarity_section_families={},
        _SIMILARITY_ROUTE_COOLDOWN_STEPS=18,
        _SIMILARITY_SECTION_MIN_FAMILIES=2,
    )


class TestGrouping:
    def test_admin_siblings_share_a_section_but_not_a_family(self):
        fams = {_similarity_route_family_key(u) for u in (ADMIN_USERS, ADMIN_USER_TOKEN, ADMIN_USER_EDIT)}
        secs = {_similarity_route_section_key(u) for u in (ADMIN_USERS, ADMIN_USER_TOKEN, ADMIN_USER_EDIT)}
        assert len(fams) > 1, "these are the siblings the loop rotates through"
        assert secs == {"/admin"}

    def test_a_different_section_is_not_grouped_in(self):
        assert _similarity_route_section_key(ACCOUNT_ABSENCE) == "/account"


class TestEscalation:
    def test_one_stalled_family_does_not_cool_the_section(self):
        ctx = _ctx()
        _maybe_escalate_similarity_section_cooldown(
            ctx, ADMIN_USERS, _similarity_route_family_key(ADMIN_USERS)
        )
        assert _get_similarity_route_cooldown(ctx, ADMIN_USER_EDIT) is None

    def test_two_stalled_siblings_cool_the_whole_section(self):
        ctx = _ctx()
        for url in (ADMIN_USERS, ADMIN_USER_EDIT):
            _maybe_escalate_similarity_section_cooldown(ctx, url, _similarity_route_family_key(url))
        # every sibling is now cooled, including one never individually stalled
        assert _get_similarity_route_cooldown(ctx, ADMIN_USER_TOKEN) is not None
        entry = _get_similarity_route_cooldown(ctx, ADMIN_USERS)
        assert "section_saturated" in str(entry.get("reason"))

    def test_the_section_cooldown_outlasts_a_per_family_one(self):
        ctx = _ctx()
        for url in (ADMIN_USERS, ADMIN_USER_EDIT):
            _maybe_escalate_similarity_section_cooldown(ctx, url, _similarity_route_family_key(url))
        entry = _get_similarity_route_cooldown(ctx, ADMIN_USERS)
        assert entry["until_step"] - ctx._current_step > ctx._SIMILARITY_ROUTE_COOLDOWN_STEPS

    def test_other_sections_stay_reachable(self):
        """Cooling /admin must not block the workflow the run is there to find."""
        ctx = _ctx()
        for url in (ADMIN_USERS, ADMIN_USER_EDIT):
            _maybe_escalate_similarity_section_cooldown(ctx, url, _similarity_route_family_key(url))
        assert _get_similarity_route_cooldown(ctx, ACCOUNT_ABSENCE) is None

    def test_cooldown_expires(self):
        ctx = _ctx()
        for url in (ADMIN_USERS, ADMIN_USER_EDIT):
            _maybe_escalate_similarity_section_cooldown(ctx, url, _similarity_route_family_key(url))
        ctx._current_step += 10_000
        assert _get_similarity_route_cooldown(ctx, ADMIN_USERS) is None

    def test_disabled_flag_is_respected(self):
        ctx = _ctx()
        ctx.enable_similarity_route_throttling = False
        for url in (ADMIN_USERS, ADMIN_USER_EDIT):
            _maybe_escalate_similarity_section_cooldown(ctx, url, _similarity_route_family_key(url))
        assert ctx._similarity_route_cooldowns == {}
