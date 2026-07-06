import os
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from agent_framework.resource_injector import GenericResourceInjector, SyntheticDataGenerator  # noqa: E402
from strategies.blackbox_login import (  # noqa: E402
    _discover_login_fields,
    _try_realworld_browser_api_login,
    _verify_authenticated_session,
    generic_login,
)
from strategies.form_ops import _fill_form_fields  # noqa: E402


class _StubHandleResult:
    def __init__(self, element):
        self._element = element

    def as_element(self):
        return self._element


class _StubElement:
    def __init__(self, tag="input", attrs=None, text="", visible=True, form=None, page=None):
        self._tag = tag
        self._attrs = attrs or {}
        self._text = text
        self._visible = visible
        self._form = form
        self._page = page
        self.fill_calls = []
        self.click_calls = 0

    def get_attribute(self, name):
        return self._attrs.get(name)

    def is_visible(self):
        return self._visible

    def text_content(self):
        return self._text

    def evaluate(self, script):
        if "tagName.toLowerCase" in script:
            return self._tag
        if "closest('form')" in script or 'closest("form")' in script:
            return self._form
        return None

    def evaluate_handle(self, script):
        if "closest(\"form\")" in script or "closest('form')" in script:
            return _StubHandleResult(self._form)
        return _StubHandleResult(None)

    def fill(self, value):
        self.fill_calls.append(value)

    def click(self):
        self.click_calls += 1
        if self._page is not None:
            self._page.url = "http://localhost:3203/"


class _StubForm:
    def __init__(self, submit_button):
        self._submit_button = submit_button

    def query_selector(self, selector):
        if selector in ("button[type='submit']", "input[type='submit']", "button"):
            return self._submit_button
        return None


class _LoginPage:
    def __init__(self):
        self.url = "http://localhost:3203/signin"
        self.fill_calls = []
        self.goto_calls = []
        self._surface_by_url = {}
        self._runtime_snapshot = {"count": 0, "console_errors": []}

    def wait_for_load_state(self, *_args, **_kwargs):
        return None

    def goto(self, url, **_kwargs):
        self.goto_calls.append(url)
        self.url = url

    def title(self):
        return ""

    def inner_text(self, _selector):
        return ""

    def query_selector(self, _selector):
        return None

    def evaluate(self, script, arg=None):
        if isinstance(arg, dict) and "backendCandidates" in arg:
            return {"ok": True, "backend": "http://localhost:3217", "verifiedUser": arg["username"]}
        stats = self._surface_by_url.get(self.url)
        if stats is not None:
            return stats
        return {"visibleCount": 6, "textLength": 80}

    def get_runtime_issue_snapshot(self):
        return self._runtime_snapshot


class _VisibilityPage:
    def evaluate(self, _script, selectors):
        return [sel == "#visible" for sel in selectors]


class _Browser:
    def __init__(self, page):
        self.page = page
        self.commands = []

    def execute(self, command):
        self.commands.append(command)
        return SimpleNamespace(extra={})

    def observe_state(self):
        return {"url": "http://localhost/form", "title": "Test Form", "html": "<form></form>"}


class _EmptyProvider:
    def get(self, _resource_type: str):
        return None


def test_discover_login_fields_prefers_stable_visible_selector_over_duplicate_id():
    page = _LoginPage()
    submit = _StubElement(
        tag="button",
        attrs={"type": "submit", "data-test": "signin-submit"},
        text="Sign In",
        page=page,
    )
    form = _StubForm(submit)
    username = _StubElement(
        attrs={"id": "username", "name": "username", "data-test": "signin-username", "type": "text"},
        form=form,
        page=page,
    )
    password = _StubElement(
        attrs={"id": "password", "name": "password", "data-test": "signin-password", "type": "password"},
        form=form,
        page=page,
    )

    page.query_selector_all = MagicMock(return_value=[username, password])
    page.evaluate = MagicMock(side_effect=lambda script, arg: 2 if "querySelectorAll" in script else None)

    fields = _discover_login_fields(page)

    assert fields["username_sel"] == "[data-test='signin-username']"
    assert fields["password_sel"] == "[data-test='signin-password']"
    assert fields["submit_sel"] == "[data-test='signin-submit']"


def test_generic_login_uses_element_handles_when_available():
    page = _LoginPage()
    username = _StubElement(attrs={"id": "username"})
    password = _StubElement(attrs={"id": "password", "type": "password"})
    submit = _StubElement(tag="button", attrs={"type": "submit"}, text="Sign In", page=page)
    browser = SimpleNamespace(page=page)
    ctx = SimpleNamespace(
        runtime=SimpleNamespace(browser=browser),
        aut_url="http://localhost:3203/signin",
        aut_name="demoapp",
        _p51_form_detector=None,
        _has_authenticated=False,
        cred_store=SimpleNamespace(add=lambda *a, **k: None, mark_verified=lambda *a, **k: None, mark_failed=lambda *a, **k: None),
        _ephemeral_credential_pairs=set(),
    )
    discovered = {
        "username_sel": "#username",
        "password_sel": "#password",
        "submit_sel": "button[type='submit']",
        "username_el": username,
        "password_el": password,
        "submit_el": submit,
    }

    with patch("strategies.blackbox_login._discover_login_fields", side_effect=[discovered, None]):
        ok = generic_login(ctx, "Heath93", "s3cret")

    assert ok is True
    assert username.fill_calls == ["Heath93"]
    assert password.fill_calls == ["s3cret"]
    assert submit.click_calls == 1
    assert page.fill_calls == []


def test_generic_login_prefers_realworld_browser_api_session_bootstrap():
    page = _LoginPage()
    browser = SimpleNamespace(page=page)
    cred_store = SimpleNamespace(
        add=MagicMock(),
        mark_verified=MagicMock(),
        mark_failed=MagicMock(),
    )
    ctx = SimpleNamespace(
        runtime=SimpleNamespace(browser=browser),
        aut_url="http://localhost:3203/signin",
        aut_name="realworld",
        _p51_form_detector=None,
        _has_authenticated=False,
        cred_store=cred_store,
        _ephemeral_credential_pairs=set(),
    )

    with patch("strategies.blackbox_login._try_realworld_browser_api_login", return_value="http://localhost:3203/personal") as api_login, \
         patch("strategies.blackbox_login._discover_login_fields", side_effect=AssertionError("should not hit form login")):
        ok = generic_login(ctx, "agentoccam_rw", "RwaPass!482")

    assert ok is True
    assert ctx._has_authenticated is True
    api_login.assert_called_once()
    cred_store.add.assert_called_once_with("realworld", "agentoccam_rw", "RwaPass!482")
    cred_store.mark_verified.assert_called_once()


def test_realworld_browser_api_login_skips_blank_verify_route():
    page = _LoginPage()
    page._surface_by_url = {
        "http://localhost:3203/": {"visibleCount": 0, "textLength": 0},
        "http://localhost:3203/personal": {"visibleCount": 0, "textLength": 0},
        "http://localhost:3203/contacts": {"visibleCount": 8, "textLength": 120},
    }
    browser = SimpleNamespace(page=page)
    ctx = SimpleNamespace(
        runtime=SimpleNamespace(browser=browser),
        aut_url="http://localhost:3203/signin",
        aut_name="realworld",
    )

    with patch("strategies.blackbox_login._discover_login_fields", return_value=None), \
         patch("strategies.blackbox_login._check_error_page", return_value=False):
        url = _try_realworld_browser_api_login(ctx, page, "agentoccam_rw", "RwaPass!482", browser=browser)

    assert url == "http://localhost:3203/contacts"
    assert "http://localhost:3203/" in page.goto_calls
    assert "http://localhost:3203/personal" in page.goto_calls
    assert "http://localhost:3203/contacts" in page.goto_calls


def test_generic_login_prefers_gadael_rest_session_bootstrap():
    page = _LoginPage()
    browser = SimpleNamespace(page=page)
    cred_store = SimpleNamespace(
        add=MagicMock(),
        mark_verified=MagicMock(),
        mark_failed=MagicMock(),
    )
    ctx = SimpleNamespace(
        runtime=SimpleNamespace(browser=browser),
        aut_url="http://localhost:3206",
        aut_name="gadael",
        _p51_form_detector=None,
        _has_authenticated=False,
        cred_store=cred_store,
        _ephemeral_credential_pairs=set(),
    )

    with patch("strategies.blackbox_login._try_gadael_rest_browser_login", return_value="http://localhost:3206/#/admin/users") as api_login, \
         patch("strategies.blackbox_login._discover_login_fields", side_effect=AssertionError("should not hit form login")):
        ok = generic_login(ctx, "admin", "Passw0rd!")

    assert ok is True
    assert ctx._has_authenticated is True
    api_login.assert_called_once()
    cred_store.add.assert_called_once_with("gadael", "admin", "Passw0rd!")
    cred_store.mark_verified.assert_called_once()


def test_generic_login_rejects_public_landing_without_protected_session_evidence():
    page = _LoginPage()
    page.url = "http://localhost:3200/login"
    page._runtime_snapshot = {
        "count": 1,
        "console_errors": [
            {"text": "Failed to load resource: the server responded with a status of 401 (Unauthorized)"}
        ],
    }
    browser = SimpleNamespace(page=page, get_runtime_issue_snapshot=page.get_runtime_issue_snapshot)
    cred_store = SimpleNamespace(
        add=MagicMock(),
        mark_verified=MagicMock(),
        mark_failed=MagicMock(),
    )
    ctx = SimpleNamespace(
        runtime=SimpleNamespace(browser=browser),
        aut_url="http://localhost:3200/",
        aut_name="4gaboards",
        _p51_form_detector=None,
        _has_authenticated=False,
        cred_store=cred_store,
        _ephemeral_credential_pairs=set(),
    )
    discovered = {
        "username_sel": "#username",
        "password_sel": "#password",
        "submit_sel": "button[type='submit']",
        "username_el": _StubElement(attrs={"id": "username"}),
        "password_el": _StubElement(attrs={"id": "password", "type": "password"}),
        "submit_el": _StubElement(tag="button", attrs={"type": "submit"}, text="Sign In", page=page),
    }

    discover_results = iter([discovered, discovered] + [None] * 16)

    with patch("strategies.blackbox_login._discover_login_fields", side_effect=lambda *_args, **_kwargs: next(discover_results)), \
         patch("strategies.blackbox_login._check_error_page", return_value=False):
        ok = generic_login(ctx, "agent.4ga@selab.test", "OrbitCedar!9482", login_url="http://localhost:3200/login")

    assert ok is False
    cred_store.mark_verified.assert_not_called()
    cred_store.mark_failed.assert_called()


def test_verify_authenticated_session_accepts_current_protected_landing_with_strong_evidence():
    page = _LoginPage()
    page.url = "http://localhost:3001/calendar/"
    browser = SimpleNamespace(page=page, get_runtime_issue_snapshot=page.get_runtime_issue_snapshot)
    ctx = SimpleNamespace(
        runtime=SimpleNamespace(browser=browser),
        aut_url="http://localhost:3001/",
        aut_name="timeoff",
    )

    with patch("strategies.blackbox_login._discover_login_fields", return_value=None), \
         patch("strategies.blackbox_login._check_error_page", return_value=False):
        verified = _verify_authenticated_session(ctx, page, browser)

    assert verified == "http://localhost:3001/calendar/"


def test_verify_authenticated_session_rejects_public_landing_with_runtime_auth_failures():
    page = _LoginPage()
    page.url = "http://localhost:3200/public/dashboard"
    page._runtime_snapshot = {
        "count": 1,
        "console_errors": [
            {"text": "Failed to load resource: the server responded with a status of 401 (Unauthorized)"}
        ],
    }
    browser = SimpleNamespace(page=page, get_runtime_issue_snapshot=page.get_runtime_issue_snapshot)
    ctx = SimpleNamespace(
        runtime=SimpleNamespace(browser=browser),
        aut_url="http://localhost:3200/",
        aut_name="4gaboards",
    )

    with patch("strategies.blackbox_login._discover_login_fields", return_value=None), \
         patch("strategies.blackbox_login._check_error_page", return_value=False):
        verified = _verify_authenticated_session(ctx, page, browser)

    assert verified is None


def test_generic_login_accepts_auth_evidence_override_after_p51_error_detected():
    page = _LoginPage()
    page.url = "http://localhost:3001/login/"
    browser = SimpleNamespace(page=page)
    cred_store = SimpleNamespace(
        add=MagicMock(),
        mark_verified=MagicMock(),
        mark_failed=MagicMock(),
    )
    detector = SimpleNamespace(
        capture_pre_submit=MagicMock(return_value={"url": "http://localhost:3001/login/"}),
        judge_post_submit=MagicMock(
            return_value=SimpleNamespace(
                success=False,
                decision_method="error_detected",
                error_messages=["synthetic error"],
                similarity_score=1.0,
            )
        ),
    )
    ctx = SimpleNamespace(
        runtime=SimpleNamespace(browser=browser),
        aut_url="http://localhost:3001/",
        aut_name="timeoff",
        _p51_form_detector=detector,
        _has_authenticated=False,
        cred_store=cred_store,
        _ephemeral_credential_pairs=set(),
    )
    discovered = {
        "username_sel": "#username",
        "password_sel": "#password",
        "submit_sel": "button[type='submit']",
        "username_el": _StubElement(attrs={"id": "username"}),
        "password_el": _StubElement(attrs={"id": "password", "type": "password"}),
        "submit_el": _StubElement(tag="button", attrs={"type": "submit"}, text="Sign In", page=page),
    }

    with patch("strategies.blackbox_login._discover_login_fields", side_effect=[discovered, None]), \
         patch("strategies.blackbox_login._check_error_page", return_value=False):
        ok = generic_login(ctx, "agent@test.local", "Passw0rd!", login_url="http://localhost:3001/login/")

    assert ok is True
    cred_store.mark_verified.assert_called_once()
    cred_store.mark_failed.assert_not_called()


def test_fill_form_fields_re_filters_hidden_dom_fields():
    visible = SimpleNamespace(
        selector="#visible",
        field_type="text",
        semantic_role="USERNAME",
        name="username",
        placeholder="Username",
        label="Username",
        code_editor="",
    )
    hidden = SimpleNamespace(
        selector="#hidden",
        field_type="password",
        semantic_role="CONFIRM_PASSWORD",
        name="confirmPassword",
        placeholder="Confirm Password",
        label="Confirm Password",
        code_editor="",
    )
    perception = SimpleNamespace(form_fields=[visible, hidden], has_login_form=False, error_signals=[])
    browser = _Browser(_VisibilityPage())
    ctx = SimpleNamespace(
        runtime=SimpleNamespace(
            browser=browser,
            site_map=SimpleNamespace(mark_element_interacted=MagicMock()),
        ),
        perceptor=SimpleNamespace(perceive=lambda _state: perception),
        generator=SyntheticDataGenerator(),
        last_state_hash="state-1",
        enable_interaction_tree=False,
        enable_input_awareness=False,
        enable_scoped_diff=False,
        _loop_ctx=SimpleNamespace(
            input_strategy=None,
            llm_service=None,
            snapshot_driver=None,
        ),
    )
    injector = GenericResourceInjector(provider=_EmptyProvider(), generator=SyntheticDataGenerator())

    with patch("strategies.form_ops._budget_check", lambda *args, **kwargs: None), \
         patch("strategies.form_ops._budget_pause", lambda *args, **kwargs: None), \
         patch("strategies.form_ops._budget_resume", lambda *args, **kwargs: None), \
         patch("agent_framework.page_perception.PagePerceptor.enrich_form_fields_from_dom", return_value=0):
        payload = _fill_form_fields(ctx, browser.observe_state(), injector)

    assert set(payload.keys()) == {"USERNAME"}
    assert payload["USERNAME"]
    assert len(browser.commands) == 1
    pairs = browser.commands[0].params["pairs"]
    assert [pair["selector"] for pair in pairs] == ["#visible"]
