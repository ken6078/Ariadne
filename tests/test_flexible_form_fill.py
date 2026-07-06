import os
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from agent_framework.resource_injector import (  # noqa: E402
    GenericResourceInjector,
    SyntheticDataGenerator,
    canonicalize_semantic_role,
)
from strategies.form_ops import _fill_form_fields  # noqa: E402


class EmptyProvider:
    def get(self, resource_type: str):
        return None


class StubBrowser:
    def __init__(self):
        self.commands = []

    def execute(self, command):
        self.commands.append(command)
        return SimpleNamespace(extra={})

    def observe_state(self):
        return {"url": "http://localhost/form", "title": "Test Form", "html": "<form></form>"}


def _make_ctx(perception, llm_service):
    browser = StubBrowser()
    runtime = SimpleNamespace(
        browser=browser,
        site_map=SimpleNamespace(mark_element_interacted=MagicMock()),
    )
    perceptor = SimpleNamespace(perceive=lambda state: perception)
    return SimpleNamespace(
        runtime=runtime,
        perceptor=perceptor,
        generator=SyntheticDataGenerator(),
        last_state_hash="oldhash",
        enable_interaction_tree=False,
        enable_input_awareness=False,
        enable_scoped_diff=False,
        _loop_ctx=SimpleNamespace(
            input_strategy=None,
            llm_service=llm_service,
            snapshot_driver=None,
        ),
    )


def test_canonicalize_semantic_role_maps_common_aliases():
    assert canonicalize_semantic_role("search") == "SEARCH_QUERY"
    assert canonicalize_semantic_role("url") == "URL_FIELD"
    assert canonicalize_semantic_role("handle") == "USERNAME"


def test_injector_uses_canonicalized_alias_roles():
    injector = GenericResourceInjector(provider=EmptyProvider(), generator=SyntheticDataGenerator())
    injected = injector.inject("url")
    assert injected.role == "URL_FIELD"
    assert injected.value == "https://example.com/test"


def test_rule_based_number_value_respects_amount_semantics():
    from strategies.form_ops import _rule_based_number_value
    from agent_framework.page_perception import FormField

    # Amount/money-like fields must not default to "1" (server minimums reject it,
    # e.g. parabank "A minimum of $100.00 must be deposited").
    for ff in (
        FormField(selector="#amt", field_type="number", semantic_role="AMOUNT"),
        FormField(selector="#a", field_type="number", label="Transfer Amount"),
        FormField(selector="#d", field_type="number", name="depositAmount"),
    ):
        assert _rule_based_number_value(ff) == "100"
    # Plain quantity/count stays "1".
    assert _rule_based_number_value(
        FormField(selector="#q", field_type="number", name="quantity")
    ) == "1"


def test_rule_based_select_value_skips_empty_and_placeholder_options():
    from strategies.form_ops import _rule_based_select_value
    from agent_framework.page_perception import FormField

    # Required selects must not be left on the empty/placeholder option (which the
    # server rejects as "is required" / "cannot be empty").
    assert _rule_based_select_value(
        FormField(selector="select#from", field_type="select",
                  name="fromAccountId", options=["", "12345", "12346"])
    ) == "12345"
    assert _rule_based_select_value(
        FormField(selector="select#p", field_type="select",
                  name="payee", options=["-- Select --", "Acme Corp", "Beta LLC"])
    ) == "Acme Corp"
    # Degenerate case (only placeholders) still returns something rather than empty.
    assert _rule_based_select_value(
        FormField(selector="select#x", field_type="select", options=["Select"])
    ) == "Select"


def test_fill_form_fields_uses_llm_values_for_unknown_fields():
    field = SimpleNamespace(
        selector="#handle",
        field_type="text",
        semantic_role="UNKNOWN",
        name="handle",
        placeholder="Choose a handle",
        label="Handle",
    )
    perception = SimpleNamespace(
        form_fields=[field],
        has_login_form=False,
        error_signals=[],
    )
    captured_fields = {}

    def _generate_form_values(fields, **kwargs):
        captured_fields["fields"] = fields
        return {"#handle": "agent007"}

    llm_service = SimpleNamespace(
        fill_enabled=True,
        classify_enabled=False,
        generate_form_values=_generate_form_values,
    )
    ctx = _make_ctx(perception, llm_service)
    injector = GenericResourceInjector(provider=EmptyProvider(), generator=SyntheticDataGenerator())

    with patch("strategies.form_ops._budget_check", lambda *args, **kwargs: None), \
         patch("strategies.form_ops._budget_pause", lambda *args, **kwargs: None), \
         patch("strategies.form_ops._budget_resume", lambda *args, **kwargs: None):
        payload = _fill_form_fields(ctx, ctx.runtime.browser.observe_state(), injector)

    assert captured_fields["fields"][0]["semantic_role"] == "UNKNOWN"
    assert payload == {"#handle": "agent007"}
    assert ctx.runtime.browser.commands
    assert ctx.runtime.browser.commands[0].params["pairs"][0]["selector"] == "#handle"
    assert ctx.runtime.browser.commands[0].params["pairs"][0]["value"] == "agent007"


def test_fill_form_fields_coerces_invalid_select_value_to_real_option():
    field = SimpleNamespace(
        selector="#employee",
        field_type="select",
        semantic_role="USERNAME",
        name="employee",
        placeholder="Select employee",
        label="Employee",
        options=["", "1", "2"],
    )
    perception = SimpleNamespace(
        form_fields=[field],
        has_login_form=False,
        error_signals=[],
    )

    def _generate_form_values(fields, **kwargs):
        assert fields[0]["selector"] == "#employee"
        return {"#employee": "johndoe123"}

    llm_service = SimpleNamespace(
        fill_enabled=True,
        classify_enabled=False,
        generate_form_values=_generate_form_values,
    )
    ctx = _make_ctx(perception, llm_service)
    injector = GenericResourceInjector(provider=EmptyProvider(), generator=SyntheticDataGenerator())

    with patch("strategies.form_ops._budget_check", lambda *args, **kwargs: None), \
         patch("strategies.form_ops._budget_pause", lambda *args, **kwargs: None), \
         patch("strategies.form_ops._budget_resume", lambda *args, **kwargs: None):
        payload = _fill_form_fields(ctx, ctx.runtime.browser.observe_state(), injector)

    assert payload == {"USERNAME": "1"}
    assert ctx.runtime.browser.commands
    pair = ctx.runtime.browser.commands[0].params["pairs"][0]
    assert pair["selector"] == "#employee"
    assert pair["type"] == "select"
    assert pair["value"] == "1"


def test_fill_form_fields_raises_below_minimum_amount_regardless_of_source():
    """A too-small amount from ANY source (here LLM) must be floored so it clears
    server minimums (parabank "A minimum of $100.00 must be deposited")."""
    field = SimpleNamespace(
        selector="#amount",
        field_type="number",
        semantic_role="UNKNOWN",
        name="amount",
        placeholder="Amount",
        label="Deposit Amount",
        options=[],
    )
    perception = SimpleNamespace(form_fields=[field], has_login_form=False, error_signals=[])

    llm_service = SimpleNamespace(
        fill_enabled=True,
        classify_enabled=False,
        generate_form_values=lambda fields, **kwargs: {"#amount": "5"},
    )
    ctx = _make_ctx(perception, llm_service)
    injector = GenericResourceInjector(provider=EmptyProvider(), generator=SyntheticDataGenerator())

    with patch("strategies.form_ops._budget_check", lambda *args, **kwargs: None), \
         patch("strategies.form_ops._budget_pause", lambda *args, **kwargs: None), \
         patch("strategies.form_ops._budget_resume", lambda *args, **kwargs: None):
        _fill_form_fields(ctx, ctx.runtime.browser.observe_state(), injector)

    pair = ctx.runtime.browser.commands[0].params["pairs"][0]
    assert pair["selector"] == "#amount"
    assert pair["value"] == "100"


def test_fill_form_fields_keeps_valid_amount_and_plain_number():
    """A valid amount is untouched; a plain non-amount number isn't inflated to 100."""
    amount = SimpleNamespace(selector="#amt", field_type="number", semantic_role="UNKNOWN",
                             name="amount", placeholder="", label="Amount", options=[])
    qty = SimpleNamespace(selector="#qty", field_type="number", semantic_role="UNKNOWN",
                          name="quantity", placeholder="", label="Quantity", options=[])
    perception = SimpleNamespace(form_fields=[amount, qty], has_login_form=False, error_signals=[])
    llm_service = SimpleNamespace(
        fill_enabled=True, classify_enabled=False,
        generate_form_values=lambda fields, **kwargs: {"#amt": "500", "#qty": "3"},
    )
    ctx = _make_ctx(perception, llm_service)
    injector = GenericResourceInjector(provider=EmptyProvider(), generator=SyntheticDataGenerator())
    with patch("strategies.form_ops._budget_check", lambda *a, **k: None), \
         patch("strategies.form_ops._budget_pause", lambda *a, **k: None), \
         patch("strategies.form_ops._budget_resume", lambda *a, **k: None):
        _fill_form_fields(ctx, ctx.runtime.browser.observe_state(), injector)
    vals = {p["selector"]: p["value"] for p in ctx.runtime.browser.commands[0].params["pairs"]}
    assert vals["#amt"] == "500"   # valid amount untouched
    assert vals["#qty"] == "3"     # plain number untouched


def _fill(perception, llm_values=None):
    llm_service = SimpleNamespace(
        fill_enabled=bool(llm_values), classify_enabled=False,
        generate_form_values=lambda fields, **kwargs: dict(llm_values or {}),
    )
    ctx = _make_ctx(perception, llm_service)
    injector = GenericResourceInjector(provider=EmptyProvider(), generator=SyntheticDataGenerator())
    with patch("strategies.form_ops._budget_check", lambda *a, **k: None), \
         patch("strategies.form_ops._budget_pause", lambda *a, **k: None), \
         patch("strategies.form_ops._budget_resume", lambda *a, **k: None):
        _fill_form_fields(ctx, ctx.runtime.browser.observe_state(), injector)
    pairs = ctx.runtime.browser.commands[0].params["pairs"]
    return {p["selector"]: p["value"] for p in pairs}, ctx


def test_confirm_field_mirrors_base_value():
    """A confirm/verify field must equal its base (billpay Verify Account, register
    Confirm Password) so the server-side match check passes."""
    account = SimpleNamespace(selector="#account", field_type="text", semantic_role="UNKNOWN",
                              name="account", placeholder="", label="Account", options=[])
    verify = SimpleNamespace(selector="#verifyAccount", field_type="text", semantic_role="UNKNOWN",
                             name="verifyAccount", placeholder="", label="Verify Account", options=[])
    perception = SimpleNamespace(form_fields=[account, verify], has_login_form=False, error_signals=[])
    vals, _ = _fill(perception, llm_values={"#account": "54321"})
    assert vals["#account"] == "54321"
    assert vals["#verifyAccount"] == vals["#account"]  # mirrored, not independent


def test_confirm_password_mirrors_password():
    pw = SimpleNamespace(selector="#password", field_type="password", semantic_role="PASSWORD",
                         name="password", placeholder="", label="Password", options=[])
    cpw = SimpleNamespace(selector="#confirmPassword", field_type="password", semantic_role="PASSWORD",
                          name="confirmPassword", placeholder="", label="Confirm Password", options=[])
    perception = SimpleNamespace(form_fields=[pw, cpw], has_login_form=False, error_signals=[])
    vals, _ = _fill(perception, llm_values={"#password": "Secret123!"})
    assert vals["#confirmPassword"] == vals["#password"] == "Secret123!"


def test_field_value_store_records_concepts():
    account = SimpleNamespace(selector="#account", field_type="text", semantic_role="UNKNOWN",
                              name="account", placeholder="", label="Account", options=[])
    perception = SimpleNamespace(form_fields=[account], has_login_form=False, error_signals=[])
    vals, ctx = _fill(perception, llm_values={"#account": "99999"})
    assert ctx._field_value_store.get("account", {}).get("value") == "99999"


def test_number_equivalence_class_rotation_on_reattempt():
    """Re-filling the same form rotates a numeric amount through equivalence classes
    (valid -> excessive -> tiny) to exercise different validation branches."""
    amount = SimpleNamespace(selector="#amount", field_type="number", semantic_role="UNKNOWN",
                             name="amount", placeholder="", label="Amount", options=[])
    perception = SimpleNamespace(form_fields=[amount], has_login_form=False, error_signals=[])
    llm_service = SimpleNamespace(fill_enabled=False, classify_enabled=False,
                                  backend_available=False, generate_form_values=lambda *a, **k: {})
    ctx = _make_ctx(perception, llm_service)
    injector = GenericResourceInjector(provider=EmptyProvider(), generator=SyntheticDataGenerator())

    def fill_once():
        with patch("strategies.form_ops._budget_check", lambda *a, **k: None), \
             patch("strategies.form_ops._budget_pause", lambda *a, **k: None), \
             patch("strategies.form_ops._budget_resume", lambda *a, **k: None):
            _fill_form_fields(ctx, ctx.runtime.browser.observe_state(), injector)
        return ctx.runtime.browser.commands[-1].params["pairs"][0]["value"]

    v0 = fill_once()  # attempt 0 -> valid happy-path value
    v1 = fill_once()  # attempt 1 -> rotated to a different equivalence class
    assert v0 == "100"
    assert v1 == "1000000"
    assert v1 != v0


def test_llm_value_escalation_fires_on_error_even_with_fill_disabled():
    """Phase 2: with LLM_FILL off but a live backend + escalation flag, a submit error
    triggers a forced LLM value fill, and the store's known-good values are supplied."""
    account = SimpleNamespace(selector="#account", field_type="text", semantic_role="UNKNOWN",
                              name="account", placeholder="", label="Account", options=[])
    err = SimpleNamespace(message="account_not_found", error_type="account_not_found")
    perception = SimpleNamespace(form_fields=[account], has_login_form=False, error_signals=[err])

    calls = {}
    def gen(fields, error_constraints=None, page_url="", page_title="", force=False):
        calls["force"] = force
        calls["constraints"] = list(error_constraints or [])
        return {"#account": "REALACCT"}

    llm_service = SimpleNamespace(fill_enabled=False, classify_enabled=False,
                                  backend_available=True, generate_form_values=gen)
    ctx = _make_ctx(perception, llm_service)
    ctx.enable_llm_value_escalation = True
    ctx._field_value_store = {"account": {"value": "12345", "source": "select_option",
                                          "semantic_role": "ACCOUNT"}}
    injector = GenericResourceInjector(provider=EmptyProvider(), generator=SyntheticDataGenerator())
    with patch("strategies.form_ops._budget_check", lambda *a, **k: None), \
         patch("strategies.form_ops._budget_pause", lambda *a, **k: None), \
         patch("strategies.form_ops._budget_resume", lambda *a, **k: None):
        _fill_form_fields(ctx, ctx.runtime.browser.observe_state(), injector)

    assert calls.get("force") is True  # escalated despite fill_enabled=False
    assert any("Known-good value" in c for c in calls.get("constraints", []))
    assert any("account_not_found" in c for c in calls.get("constraints", []))
    pair = ctx.runtime.browser.commands[-1].params["pairs"][0]
    assert pair["value"] == "REALACCT"


def test_llm_escalation_supplies_real_resource_pool_ids():
    """Phase 2 must hand the LLM the real harvested ids so it can fix 'account not
    found' by picking one that EXISTS instead of inventing another synthetic number."""
    account = SimpleNamespace(selector="#toAccount", field_type="text", semantic_role="UNKNOWN",
                              name="toAccount", placeholder="", label="", options=[])
    err = SimpleNamespace(message="account not found", error_type="account_not_found")
    perception = SimpleNamespace(form_fields=[account], has_login_form=False, error_signals=[err])

    calls = {}
    def gen(fields, error_constraints=None, page_url="", page_title="", force=False):
        calls["constraints"] = list(error_constraints or [])
        return {"#toAccount": "13455"}

    llm_service = SimpleNamespace(fill_enabled=False, classify_enabled=False,
                                  backend_available=True, generate_form_values=gen)
    ctx = _make_ctx(perception, llm_service)
    ctx.enable_llm_value_escalation = True
    ctx._resource_id_pool = {"ACCOUNT": ["13455", "13456"]}
    injector = GenericResourceInjector(provider=EmptyProvider(), generator=SyntheticDataGenerator())
    with patch("strategies.form_ops._budget_check", lambda *a, **k: None), \
         patch("strategies.form_ops._budget_pause", lambda *a, **k: None), \
         patch("strategies.form_ops._budget_resume", lambda *a, **k: None):
        _fill_form_fields(ctx, ctx.runtime.browser.observe_state(), injector)

    cons = calls.get("constraints", [])
    assert any("Real existing ACCOUNT ids" in c and "13455" in c for c in cons)


def test_llm_value_escalation_stays_off_without_flag_or_backend():
    """No escalation when the flag is off or no backend is live (default safe state)."""
    account = SimpleNamespace(selector="#account", field_type="text", semantic_role="UNKNOWN",
                              name="account", placeholder="", label="Account", options=[])
    err = SimpleNamespace(message="account_not_found", error_type="account_not_found")
    perception = SimpleNamespace(form_fields=[account], has_login_form=False, error_signals=[err])
    fired = {"n": 0}
    def gen(fields, error_constraints=None, page_url="", page_title="", force=False):
        fired["n"] += 1
        return {"#account": "X"}
    # backend available but flag OFF -> no escalation
    llm_service = SimpleNamespace(fill_enabled=False, classify_enabled=False,
                                  backend_available=True, generate_form_values=gen)
    ctx = _make_ctx(perception, llm_service)
    injector = GenericResourceInjector(provider=EmptyProvider(), generator=SyntheticDataGenerator())
    with patch("strategies.form_ops._budget_check", lambda *a, **k: None), \
         patch("strategies.form_ops._budget_pause", lambda *a, **k: None), \
         patch("strategies.form_ops._budget_resume", lambda *a, **k: None):
        _fill_form_fields(ctx, ctx.runtime.browser.observe_state(), injector)
    assert fired["n"] == 0


# ── Cross-form real resource-ID reuse ───────────────────────────────────────
from strategies.form_ops import (  # noqa: E402
    _identity_role_key,
    _is_real_resource_id,
    _resource_pool_add,
    _resource_pool_get,
    _harvest_real_ids_from_page,
    _harvest_ids_from_url,
    _looks_like_id_value,
)


def test_harvest_domain_ids_from_url_and_links():
    """Rule half: <noun>Id=<val> in the page URL + href links → typed pool buckets."""
    ctx = SimpleNamespace()
    url = "http://localhost:3204/agilefant/editStory.action?storyId=42&projectId=7"
    html = ('<a href="editBacklog.action?backlogId=13">b</a>'
            '<form action="qr.action?iterationId=88"></form>'
            '<div style="grid-template: 1fr">noise: gridId=999 in css-ish text</div>')
    _harvest_real_ids_from_page(ctx, url, html)
    pool = ctx._resource_id_pool
    assert pool.get("STORY") == ["42"]
    assert pool.get("PROJECT") == ["7"]
    assert pool.get("BACKLOG") == ["13"]
    assert pool.get("ITERATION") == ["88"]
    # gridId is a UI noun in the stoplist AND not in a navigational context → ignored
    assert "GRID" not in pool


def test_harvest_ignores_session_tokens():
    ctx = SimpleNamespace()
    _harvest_ids_from_url(ctx, "index.htm;jsessionid=ABC123?sessionId=99")
    pool = getattr(ctx, "_resource_id_pool", {})
    assert "JSESSION" not in pool and "SESSION" not in pool


def test_looks_like_id_value_accepts_small_ids_rejects_words():
    assert _looks_like_id_value("42")          # small numeric id must pass
    assert _looks_like_id_value("7")
    assert _looks_like_id_value("a1b2c3")      # slug/uuid-ish
    assert not _looks_like_id_value("0")
    assert not _looks_like_id_value("story")   # a bare word is not an id
    assert not _looks_like_id_value("")


def test_harvested_typed_ids_reach_llm_escalation():
    """End-to-end of the split: rules harvest storyId → pool; the existing Phase 2
    escalation hands that typed id to the LLM to match onto a generic ref field."""
    obj = SimpleNamespace(selector="#objectIdInput", field_type="text",
                          semantic_role="UNKNOWN", name="objectIdInput",
                          placeholder="", label="", options=[])
    err = SimpleNamespace(message="object not found", error_type="not_found")
    perception = SimpleNamespace(form_fields=[obj], has_login_form=False, error_signals=[err])

    calls = {}
    def gen(fields, error_constraints=None, page_url="", page_title="", force=False):
        calls["constraints"] = list(error_constraints or [])
        return {"#objectIdInput": "42"}

    llm_service = SimpleNamespace(fill_enabled=False, classify_enabled=False,
                                  backend_available=True, generate_form_values=gen)

    class _Browser(StubBrowser):
        def observe_state(self):
            return {"url": "http://x/editStory.action?storyId=42", "title": "t",
                    "html": "<form></form>"}

    ctx = _make_ctx(perception, llm_service)
    ctx.runtime.browser = _Browser()
    ctx.enable_llm_value_escalation = True
    injector = GenericResourceInjector(provider=EmptyProvider(), generator=SyntheticDataGenerator())
    with patch("strategies.form_ops._budget_check", lambda *a, **k: None), \
         patch("strategies.form_ops._budget_pause", lambda *a, **k: None), \
         patch("strategies.form_ops._budget_resume", lambda *a, **k: None):
        _fill_form_fields(ctx, ctx.runtime.browser.observe_state(), injector)

    assert ctx._resource_id_pool.get("STORY") == ["42"]       # harvested by rules
    assert any("STORY" in c and "42" in c for c in calls.get("constraints", []))  # fed to LLM


from strategies.form_ops import _pick_form_commit_button, _confirm_mirror_lookup  # noqa: E402


def test_confirm_mirror_lookup_prefix_matches_compound_base():
    # billpay: verifyAccount (stripped concept "account") must mirror payee.accountNumber,
    # NOT fromAccountId — prefix match hits "accountnumber", not "fromaccountid".
    filled = {"accountnumber.payee": "13455", "fromaccountid": "99999", "name.payee": "Bob"}
    assert _confirm_mirror_lookup("account", filled) == "13455"


def test_confirm_mirror_lookup_exact_still_works():
    assert _confirm_mirror_lookup("password", {"password": "Secret1!"}) == "Secret1!"


def test_confirm_mirror_lookup_ambiguous_returns_none():
    # two distinct fields both prefix-match "account" → don't guess a mirror
    assert _confirm_mirror_lookup("account", {"accountnumber": "1", "accountid": "2"}) is None


def test_confirm_mirror_lookup_no_match_returns_none():
    assert _confirm_mirror_lookup("email", {"accountnumber.payee": "13455"}) is None


class _FakeBtn:
    def __init__(self, *, value="", text="", visible=True, name="", bid=""):
        self._a = {"value": value, "aria-label": "", "id": bid, "name": name}
        self._text, self._vis = text, visible

    def is_visible(self):
        return self._vis

    def get_attribute(self, k):
        return self._a.get(k, "")

    def inner_text(self):
        return self._text


class _FakeForm:
    def __init__(self, btns):
        self._btns = btns

    def query_selector_all(self, _sel):
        return self._btns


def test_pick_commit_button_matches_transaction_verb():
    form = _FakeForm([
        _FakeBtn(value="Cancel"),
        _FakeBtn(value="Send Payment"),   # parabank billpay commit (input type=button)
    ])
    btn = _pick_form_commit_button(form)
    assert btn is not None and btn.get_attribute("value") == "Send Payment"


def test_pick_commit_button_excludes_negatives_and_invisible():
    form = _FakeForm([_FakeBtn(value="Reset"), _FakeBtn(value="Clear"),
                      _FakeBtn(value="Open New Account", visible=False)])
    assert _pick_form_commit_button(form) is None  # only negatives + invisible


def test_pick_commit_button_sole_unlabelled_candidate():
    # a single unlabelled button is taken; among several unlabelled we don't guess
    assert _pick_form_commit_button(_FakeForm([_FakeBtn(bid="go")])) is not None
    assert _pick_form_commit_button(_FakeForm([_FakeBtn(bid="a"), _FakeBtn(bid="b")])) is None


def _sel(**kw):
    base = dict(selector="", field_type="text", semantic_role="UNKNOWN",
                name="", placeholder="", label="", options=[])
    base.update(kw)
    return SimpleNamespace(**base)


def _multi_ctx():
    """A ctx whose perceived form can be swapped between successive fills."""
    holder = {"perception": None}
    llm_holder = {"values": {}}
    llm_service = SimpleNamespace(
        fill_enabled=True, classify_enabled=False,
        generate_form_values=lambda fields, **kw: dict(llm_holder["values"]),
    )
    ctx = _make_ctx(holder, llm_service)  # placeholder; perceptor swapped below
    ctx.perceptor = SimpleNamespace(perceive=lambda state: holder["perception"])
    injector = GenericResourceInjector(provider=EmptyProvider(), generator=SyntheticDataGenerator())

    def fill(perception, llm_values=None):
        holder["perception"] = perception
        llm_holder["values"] = llm_values or {}
        with patch("strategies.form_ops._budget_check", lambda *a, **k: None), \
             patch("strategies.form_ops._budget_pause", lambda *a, **k: None), \
             patch("strategies.form_ops._budget_resume", lambda *a, **k: None):
            _fill_form_fields(ctx, ctx.runtime.browser.observe_state(), injector)
        pairs = ctx.runtime.browser.commands[-1].params["pairs"]
        return {p["selector"]: p["value"] for p in pairs}

    return ctx, fill


def test_identity_role_key_buckets_select_and_text_together():
    sel = _sel(selector="#fromAccountId", field_type="select", semantic_role="ACCOUNT",
               name="fromAccountId")
    txt = _sel(selector="#payeeAccount", name="payeeAccount")  # UNKNOWN role, marker match
    assert _identity_role_key(sel) == "ACCOUNT"
    assert _identity_role_key(txt) == "ACCOUNT"  # same bucket → cross-form reuse
    assert _identity_role_key(_sel(selector="#note", name="note")) is None


def test_identity_role_key_ignores_object_attribute_namespace():
    """Regression (2139 run): register fields share a 'customer.*' namespace but are
    ATTRIBUTES, not account references — they must NOT bucket into a reuse pool."""
    for name in ("customer.firstName", "customer.lastName", "customer.address.city",
                 "customer.address.street", "customer.phoneNumber", "customer.ssn",
                 "customer.username", "customer.address.zipCode"):
        ff = _sel(selector="#" + name.replace(".", "\\."), name=name)
        assert _identity_role_key(ff) is None, name
    # genuine references still bucket
    assert _identity_role_key(_sel(name="fromAccountId")) == "ACCOUNT"
    assert _identity_role_key(_sel(name="payee.account")) == "ACCOUNT"
    assert _identity_role_key(_sel(name="task.assignee")) == "ASSIGNEE"


def test_is_real_resource_id_rejects_free_text_attributes():
    assert not _is_real_resource_id("Springfield")   # city
    assert not _is_real_resource_id("John")          # name
    assert not _is_real_resource_id("123 Elm St")    # address (whitespace)
    assert not _is_real_resource_id("agiuoo")        # synthetic, no digit
    assert _is_real_resource_id("13455")             # numeric account id
    assert _is_real_resource_id("ACC-1023")          # alnum id, no space


def test_empty_fill_clears_stale_last_filled_selector():
    """When a form has no fillable fields (agilefant ExtJS edit page whose input hasn't
    rendered yet), the submit anchor must be cleared so P40-Auto doesn't chase a prior
    page's selector (#changeToSelection / #objectIdInput)."""
    only_button = SimpleNamespace(selector="#save", field_type="submit",
                                  semantic_role="SUBMIT", name="Save", placeholder="",
                                  label="", options=[])
    perception = SimpleNamespace(form_fields=[only_button], has_login_form=False, error_signals=[])
    llm_service = SimpleNamespace(fill_enabled=False, classify_enabled=False,
                                  generate_form_values=lambda *a, **k: {})
    ctx = _make_ctx(perception, llm_service)
    ctx._last_filled_selector = "#changeToSelection"   # stale from a prior page
    injector = GenericResourceInjector(provider=EmptyProvider(), generator=SyntheticDataGenerator())
    with patch("strategies.form_ops._budget_check", lambda *a, **k: None), \
         patch("strategies.form_ops._budget_pause", lambda *a, **k: None), \
         patch("strategies.form_ops._budget_resume", lambda *a, **k: None):
        _fill_form_fields(ctx, ctx.runtime.browser.observe_state(), injector)
    assert ctx._last_filled_selector is None


def test_object_attribute_field_not_reused_from_pool():
    """Even with a populated ACCOUNT pool, a customer.firstName field is untouched."""
    ctx, fill = _multi_ctx()
    ctx._resource_id_pool = {"ACCOUNT": ["13455"]}
    form = SimpleNamespace(
        form_fields=[_sel(selector="#firstName", name="customer.firstName")],
        has_login_form=False, error_signals=[])
    v = fill(form)
    assert v["#firstName"] != "13455"                # attribute, not a reference


def test_is_real_resource_id_rejects_synthetic():
    assert _is_real_resource_id("13455")
    assert _is_real_resource_id("valid_user@test.local")
    assert not _is_real_resource_id("test")
    assert not _is_real_resource_id("")
    assert not _is_real_resource_id("1")  # synthetic placeholder


def test_resource_pool_add_get_dedup_and_recency():
    ctx = SimpleNamespace()
    _resource_pool_add(ctx, "ACCOUNT", "111")
    _resource_pool_add(ctx, "ACCOUNT", "222")
    _resource_pool_add(ctx, "ACCOUNT", "111")  # re-seen → moves to front
    assert ctx._resource_id_pool["ACCOUNT"] == ["111", "222"]
    assert _resource_pool_get(ctx, "ACCOUNT") == "111"
    assert _resource_pool_get(ctx, "ACCOUNT", exclude="111") == "222"
    _resource_pool_add(ctx, "ACCOUNT", "test")  # synthetic → not stored
    assert "test" not in ctx._resource_id_pool["ACCOUNT"]


def test_real_id_harvested_from_select_reused_in_later_text_field():
    """parabank shape: openaccount fromAccountId <select> exposes real account ids;
    a later billpay payee-account TEXT field reuses one instead of a synthetic 'test'."""
    ctx, fill = _multi_ctx()

    form1 = SimpleNamespace(
        form_fields=[_sel(selector="#fromAccountId", field_type="select",
                          semantic_role="ACCOUNT", name="fromAccountId",
                          options=["", "13455", "13456"])],
        has_login_form=False, error_signals=[])
    v1 = fill(form1)
    assert v1["#fromAccountId"] == "13455"           # real option picked
    assert ctx._resource_id_pool["ACCOUNT"] == ["13455"]  # harvested

    form2 = SimpleNamespace(
        form_fields=[_sel(selector="#payeeAccount", name="payeeAccount")],
        has_login_form=False, error_signals=[])
    v2 = fill(form2)
    assert v2["#payeeAccount"] == "13455"            # reused, not "test"


def test_resource_reuse_disabled_by_env_leaves_synthetic():
    ctx, fill = _multi_ctx()
    form1 = SimpleNamespace(
        form_fields=[_sel(selector="#fromAccountId", field_type="select",
                          semantic_role="ACCOUNT", name="fromAccountId",
                          options=["", "13455"])],
        has_login_form=False, error_signals=[])
    form2 = SimpleNamespace(
        form_fields=[_sel(selector="#payeeAccount", name="payeeAccount")],
        has_login_form=False, error_signals=[])
    with patch.dict(os.environ, {"RESOURCE_ID_REUSE": "0"}):
        fill(form1)
        v2 = fill(form2)
    assert v2["#payeeAccount"] == "test"             # kill switch → no reuse


def test_resource_reuse_prefers_pooled_id_over_llm_fabrication():
    """Foreign-key correctness: an LLM's id-SHAPED guess ('88888') that is NOT a real
    produced id (not in the pool) breaks the resource association, so a real pooled id
    must replace it. A value that IS a known pooled id is kept."""
    ctx, fill = _multi_ctx()
    ctx._resource_id_pool = {"ACCOUNT": ["13455"]}   # the only REAL produced account
    form = SimpleNamespace(
        form_fields=[_sel(selector="#toAccount", name="toAccount")],
        has_login_form=False, error_signals=[])
    # id-shaped but fabricated (not in pool) → replaced by the real pooled id
    v = fill(form, llm_values={"#toAccount": "88888"})
    assert v["#toAccount"] == "13455"

    # a value that IS a known pooled id → kept (already a valid association)
    ctx2, fill2 = _multi_ctx()
    ctx2._resource_id_pool = {"ACCOUNT": ["13455", "13566"]}
    form2 = SimpleNamespace(
        form_fields=[_sel(selector="#toAccount", name="toAccount")],
        has_login_form=False, error_signals=[])
    v2 = fill2(form2, llm_values={"#toAccount": "13566"})
    assert v2["#toAccount"] == "13566"
