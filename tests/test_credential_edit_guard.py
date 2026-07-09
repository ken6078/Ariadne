import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from agent_framework.page_perception import FormField  # noqa: E402
from strategies.form_ops import (  # noqa: E402
    _credential_field_kind,
    _guard_credential_edit_fields,
)


class _Ctx:
    def __init__(self, authenticated=False):
        self._has_authenticated = authenticated


class _Page:
    """Stub live page: input_value returns whatever prefilled values we seed."""
    def __init__(self, values=None):
        self._values = values or {}

    def input_value(self, selector, timeout=None):
        return self._values.get(selector, "")


def _email(sel="#email"):
    return FormField(selector=sel, field_type="email", name="email", semantic_role="EMAIL")


def _password(sel="#password"):
    return FormField(selector=sel, field_type="password", name="password", semantic_role="PASSWORD")


def _text(sel="#firstname", name="name.first"):
    return FormField(selector=sel, field_type="text", name=name, semantic_role="NAME")


def _sel(fields):
    return {f.selector for f in fields}


# ── _credential_field_kind ───────────────────────────────────────────────────

def test_kind_classifies_password_and_email():
    assert _credential_field_kind(_password()) == "password"
    assert _credential_field_kind(_email()) == "identity"


def test_kind_ignores_ordinary_and_account_number_fields():
    # 'ACCOUNT' role is parabank's bank-account-number, NOT a login identity.
    acct = FormField(selector="#acct", field_type="text", name="fromAccountId",
                     semantic_role="ACCOUNT")
    assert _credential_field_kind(acct) is None
    assert _credential_field_kind(_text()) is None


# ── the KeystoneJS regression: register-window sabotage (NOT yet authenticated) ──

def test_register_window_users_page_drops_credentials_when_unauthenticated():
    # The exact bug: /keystone/users is perceived as a REGISTER_FORM and filled during the
    # pre-login registration window (ctx._has_authenticated is still False). It is an
    # account/user edit surface, so credentials must be dropped regardless of auth state.
    ctx = _Ctx(authenticated=False)
    state = {"url": "http://localhost:3002/keystone/users?search=Agent+Geovd"}
    fields = [_email(), _password(), _text()]
    kept = _guard_credential_edit_fields(ctx, state, fields, _Page())
    assert _sel(kept) == {"#firstname"}


def test_self_edit_page_drops_email_and_password():
    ctx = _Ctx(authenticated=True)
    state = {"url": "http://localhost:3002/keystone/users/6a4e6105283dc002e205f79e"}
    page = _Page({"#email": "vector@selab.com"})
    kept = _guard_credential_edit_fields(ctx, state, [_email(), _password(), _text()], page)
    assert _sel(kept) == {"#firstname"}


def test_edit_page_drops_password_even_when_blank():
    ctx = _Ctx(authenticated=True)
    state = {"url": "http://localhost:3002/keystone/users/abc"}
    kept = _guard_credential_edit_fields(ctx, state, [_password(), _text()], _Page())
    assert _sel(kept) == {"#firstname"}


# ── login / registration must still work ─────────────────────────────────────

def test_login_page_still_fills_credentials():
    # Redirect carries "users" in the query, but the path is /keystone/signin → allowed.
    ctx = _Ctx(authenticated=True)
    state = {"url": "http://localhost:3002/keystone/signin?from=/keystone/users/abc"}
    kept = _guard_credential_edit_fields(ctx, state, [_email(), _password()], _Page())
    assert _sel(kept) == {"#email", "#password"}


def test_register_page_allows_credentials():
    ctx = _Ctx(authenticated=False)
    state = {"url": "http://localhost:4567/register"}
    kept = _guard_credential_edit_fields(ctx, state, [_email(), _password()], _Page())
    assert _sel(kept) == {"#email", "#password"}


def test_plain_login_url_not_in_allowlist_still_fills_password():
    # A login form at an unusual path (parabank /index.htm) is neither a known login/
    # register path nor an account/edit surface: the blank password must stay fillable so
    # the agent can still log in.
    ctx = _Ctx(authenticated=False)
    state = {"url": "http://localhost:8080/parabank/index.htm"}
    kept = _guard_credential_edit_fields(ctx, state, [_email(), _password()], _Page())
    assert _sel(kept) == {"#email", "#password"}


# ── ordinary (non-edit) pages ────────────────────────────────────────────────

def test_contact_form_blank_email_stays_fillable():
    # /contact is not an account/edit surface and the email is blank → still fillable.
    ctx = _Ctx(authenticated=True)
    state = {"url": "http://localhost:3002/contact"}
    fields = [_email(), _text(sel="#msg", name="message")]
    kept = _guard_credential_edit_fields(ctx, state, fields, _Page())
    assert _sel(kept) == {"#email", "#msg"}


def test_ordinary_page_prefilled_email_is_protected():
    # A pre-filled email on a non-login ordinary page is still protected (don't overwrite).
    ctx = _Ctx(authenticated=False)
    state = {"url": "http://localhost:3002/some/page"}
    page = _Page({"#email": "existing@x.com"})
    kept = _guard_credential_edit_fields(ctx, state, [_email(), _text()], page)
    assert _sel(kept) == {"#firstname"}


def test_kill_switch_disables_guard():
    ctx = _Ctx(authenticated=False)
    state = {"url": "http://localhost:3002/keystone/users/abc"}
    page = _Page({"#email": "vector@selab.com"})
    os.environ["CREDENTIAL_EDIT_GUARD"] = "0"
    try:
        kept = _guard_credential_edit_fields(ctx, state, [_email(), _password()], page)
        assert _sel(kept) == {"#email", "#password"}
    finally:
        del os.environ["CREDENTIAL_EDIT_GUARD"]
