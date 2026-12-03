"""Phase 1 of the ComponentInteractionMemory step-plan extension: memory can hold/
suggest an executable step-plan recipe (for widgets the closed recipe_type vocabulary
can't express, e.g. agilefant dynamictable inline edit), and the driver can run it."""
import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.component_memory import (  # noqa: E402
    ComponentInteractionMemory, build_component_signature, validate_step_plan,
)
from infrastructure.browser_drivers import PlaywrightDriver  # noqa: E402
from agent_framework import ActionCommand  # noqa: E402  (ensures ActionResult import path is warm)

# agilefant dynamictable inline-edit recipe (verified live: click cell -> spawned
# input.dynamics-editor-element -> type -> blur -> AJAX auto-save).
DYNTABLE_PLAN = [
    {"op": "click_anchor"},
    {"op": "await", "sel": "input.dynamics-editor-element", "ms": 1200},
    {"op": "type", "sel": "input.dynamics-editor-element", "val": "{value}"},
    {"op": "blur", "sel": "input.dynamics-editor-element"},
]


def _sig(**kw):
    base = dict(field_type="dynamictable_cell", semantic_role="UNKNOWN",
                name_attr="", id_attr="dynamictable-cell-2", label_text="Name", selector="#dynamictable-cell-2")
    base.update(kw)
    return build_component_signature(**base)


def test_validate_step_plan():
    assert validate_step_plan(DYNTABLE_PLAN)
    assert not validate_step_plan([{"op": "sudo_rm"}])   # unknown op rejected
    assert not validate_step_plan([])
    assert not validate_step_plan(None)


def test_memory_stores_and_suggests_step_plan():
    mem = ComponentInteractionMemory()
    sig = _sig()
    mem.remember_success(sig, "step_plan", source="llm", steps=DYNTABLE_PLAN)
    sug = mem.suggest(sig)
    assert sug is not None
    assert sug.recipe_type == "step_plan"
    assert sug.steps == DYNTABLE_PLAN


def test_malformed_step_plan_not_stored():
    mem = ComponentInteractionMemory()
    sig = _sig()
    mem.remember_success(sig, "step_plan", steps=[{"op": "danger"}])  # invalid → ignored
    assert mem.suggest(sig) is None


def test_similar_dynamictable_cell_reuses_step_plan():
    # a different cell of the same widget kind should reuse the learned plan
    mem = ComponentInteractionMemory()
    mem.remember_success(_sig(id_attr="dynamictable-cell-2", label_text="Name"),
                         "step_plan", steps=DYNTABLE_PLAN)
    sug = mem.suggest(_sig(id_attr="dynamictable-cell-8", label_text="End Date",
                           selector="#dynamictable-cell-8"))
    assert sug is not None and sug.steps == DYNTABLE_PLAN


class _FakePage:
    def __init__(self):
        self.ops = []

    def eval_on_selector(self, sel, script):
        self.ops.append(("eval", sel, "click" if "click" in script else "blur"))

    def wait_for_selector(self, sel, state=None, timeout=None):
        self.ops.append(("await", sel))

    def fill(self, sel, val):
        self.ops.append(("fill", sel, val))

    def dispatch_event(self, sel, ev):
        self.ops.append(("dispatch", sel, ev))

    def press(self, sel, key):
        self.ops.append(("press", sel, key))

    def wait_for_timeout(self, ms):
        self.ops.append(("wait", ms))

    def wait_for_load_state(self, state, timeout=None):
        pass


def test_is_save_request_distinguishes_writes_from_reads():
    from strategies.form_ops import _is_save_request
    R = lambda m, u: SimpleNamespace(method=m, url=u)
    assert _is_save_request(R("POST", "http://x/ajax/storeProject.action"))
    assert _is_save_request(R("POST", "http://x/ajax/updateStory.action"))
    assert _is_save_request(R("PUT", "http://x/api/backlog/9"))          # PUT is a write
    # mutation endpoints with NO save-verb name are still writes (parabank counterexamples
    # that were missed → the agent hammered them, never marking the form done)
    assert _is_save_request(R("POST", "http://x/parabank/services_proxy/bank/billpay?accountId=1&amount=1"))
    assert _is_save_request(R("POST", "http://x/parabank/services_proxy/bank/transfer?amount=5"))
    assert _is_save_request(R("POST", "http://x/parabank/services/LoanProcessor"))
    # reads that fire on a cell click must NOT count as a commit (the 0202-run bug)
    assert not _is_save_request(R("POST", "http://x/ajax/retrieveSubBacklogs.action"))
    assert not _is_save_request(R("POST", "http://x/ajax/projectPortfolioData.action"))  # 'data' = read
    assert not _is_save_request(R("GET", "http://x/ajax/storeProject.action"))  # GET never a commit


def test_inline_edit_discovery_commits_and_learns():
    """The behaviour-based inline-edit scan applies the generic step-plan to data
    cells that actually commit (POST), learns the recipe, and ignores read-only cells."""
    from strategies.form_ops import _scan_inline_edit_widget
    from core.component_memory import ComponentInteractionMemory

    class _Cell:
        def __init__(self, cid, text, commits):
            self._id, self._text, self.commits = cid, text, commits
        def is_visible(self): return True
        def inner_text(self): return self._text
        def query_selector(self, _sel): return None  # leaf cell, no interactive child
        def evaluate(self, _script): return "#" + self._id

    class _Req:
        def __init__(self, method, url): self.method, self.url = method, url

    class _Page:
        def __init__(self, cells): self._cells = cells
        def query_selector_all(self, _sel): return self._cells

    class _Driver:
        def __init__(self, cells): self.page = _Page(cells)
        def execute_interaction_steps(self, sel, val, steps):
            cell = next((c for c in self.page._cells if "#" + c._id == sel), None)
            # a real editable cell fires a SAVE POST; a read-only cell only a READ POST
            # (which must NOT count as a commit)
            if cell and cell.commits:
                reqs = [_Req("POST", "http://x/ajax/storeProject.action")]
            else:
                reqs = [_Req("POST", "http://x/ajax/retrieveSubBacklogs.action")]
            return SimpleNamespace(success=True, extra={"api_requests": reqs})

    cells = [_Cell("name", "Example project", commits=True),   # editable → commits
             _Cell("refid", "backlog:6", commits=False)]       # read-only → no POST
    mem = ComponentInteractionMemory()
    n = _scan_inline_edit_widget(_Driver(cells), mem, max_probes=5, max_commits=4)
    assert n == 1                                              # only the committing cell
    recipes = [e.recipe.recipe_type for e in mem._entries.values()]
    assert recipes == ["step_plan"]


def test_create_action_scan_creates_and_learns():
    """'Create X' action affordances (agilefant Create-story caption) → real-click →
    new row → type → Enter → create POST; only real create/save POSTs count."""
    from strategies.form_ops import _scan_create_actions
    from core.component_memory import ComponentInteractionMemory

    class _El:
        def __init__(self, text, save_ep): self._t, self._ep = text, save_ep
        def is_visible(self): return True
        def inner_text(self): return self._t
        def evaluate(self, _s): return "#" + self._t.replace(" ", "_")

    class _Req:
        def __init__(self, u): self.method, self.url = "POST", u

    class _Driver:
        def __init__(self, els): self.page = SimpleNamespace(query_selector_all=lambda _s: els)
        def execute_interaction_steps(self, sel, val, steps):
            ep = next((e._ep for e in self.page.query_selector_all("") if "#" + e._t.replace(" ", "_") == sel), None)
            reqs = [_Req("http://x/ajax/" + ep)] if ep else []
            return SimpleNamespace(success=True, extra={"api_requests": reqs})

    els = [_El("Create story", "createStory.action"),   # → real create POST
           _El("Search", None),                          # not a create action (regex)
           _El("Create task", "createTask.action")]
    mem = ComponentInteractionMemory()
    n = _scan_create_actions(_Driver(els), mem, max_probes=6, max_creates=3)
    assert n == 2
    assert all(e.recipe.recipe_type == "step_plan" for e in mem._entries.values())


def test_dialog_create_scan_noop_without_triggers():
    """On a non-agilefant page (no a[id^=createNew]) the dialog-create scan is a no-op."""
    from strategies.form_ops import _scan_dialog_create_actions
    from core.component_memory import ComponentInteractionMemory

    class _Driver:
        base_url = "http://x"
        page = SimpleNamespace(evaluate=lambda _js: [])  # no createNew triggers
    assert _scan_dialog_create_actions(_Driver(), ComponentInteractionMemory()) == 0


def test_inline_edit_early_bail_on_non_widget():
    """A normal page (no cell commits) bails after a few probes instead of clicking all."""
    from strategies.form_ops import _scan_inline_edit_widget
    from core.component_memory import ComponentInteractionMemory

    class _Cell:
        def __init__(self, i): self.i = i
        def is_visible(self): return True
        def inner_text(self): return f"data {self.i}"
        def query_selector(self, _sel): return None
        def evaluate(self, _script): return f"#c{self.i}"

    class _Driver:
        calls = 0
        def __init__(self, cells): self.page = SimpleNamespace(query_selector_all=lambda _s: cells)
        def execute_interaction_steps(self, sel, val, steps):
            _Driver.calls += 1
            return SimpleNamespace(success=True, extra={"api_requests": []})  # never commits

    cells = [_Cell(i) for i in range(20)]
    n = _scan_inline_edit_widget(_Driver(cells), ComponentInteractionMemory())
    assert n == 0
    assert _Driver.calls <= 3   # early bail, didn't probe all 20


def test_submit_write_effect_detects_commit_vs_silent_noop():
    """Post-submit self-awareness: a submit that fires a real create/save POST is
    marked committed; one that fires nothing (or only a read) is a silent no-op."""
    from strategies.form_ops import _record_submit_write_effect

    class _Req:
        def __init__(self, method, url): self.method, self.url = method, url

    class _Ctx:
        def __init__(self, captured):
            self._last_submit_committed = None
            self._last_submit_write_effects = []
            drain = lambda: captured
            self.runtime = SimpleNamespace(browser=SimpleNamespace(drain_captured_requests=drain))

    # real openaccount write → committed
    ctx = _Ctx([_Req("POST", "http://x/parabank/services_proxy/bank/createAccount?fromAccountId=13566")])
    _record_submit_write_effect(ctx)
    assert ctx._last_submit_committed is True
    assert ctx._last_submit_write_effects and "createAccount" in ctx._last_submit_write_effects[0]

    # only a read POST fired (click side-effect) → silent no-op
    ctx = _Ctx([_Req("POST", "http://x/ajax/retrieveSubBacklogs.action")])
    _record_submit_write_effect(ctx)
    assert ctx._last_submit_committed is False

    # nothing fired → silent no-op
    ctx = _Ctx([])
    _record_submit_write_effect(ctx)
    assert ctx._last_submit_committed is False

    # execute-path: requests arrive via result.extra, buffer untouched
    ctx = _Ctx([])  # drain would return nothing
    res = SimpleNamespace(extra={"api_requests": [_Req("POST", "http://x/ajax/storeProject.action")]})
    _record_submit_write_effect(ctx, from_result=res)
    assert ctx._last_submit_committed is True


def test_completeness_value_by_type():
    from strategies.form_ops import _completeness_value
    assert _completeness_value({"type": "email"}) == "test@example.com"
    assert _completeness_value({"type": "number"}) == "100"
    assert _completeness_value({"type": "text"}) == "Test"
    assert _completeness_value({"type": "password"})  # non-empty
    # select picks a real (non-placeholder) option
    assert _completeness_value({"type": "select", "options": ["", "13566", "13567"]}) == "13566"
    assert _completeness_value({"type": "select", "options": []}) == ""


def test_sweep_fills_empty_form_fields():
    """The pre-submit sweep fills empty fillable fields in the target form via the live
    DOM (NOT gated on HTML `required`, since server-validated forms don't set it),
    skips already-filled ones, and honours the auth-unsafe URL guard."""
    from strategies.form_ops import _sweep_required_empty_fields

    class _Page:
        def __init__(self, url, fields):
            self.url, self._fields = url, fields
            self.filled = {}
        def evaluate(self, _js, *args): return self._fields   # accepts the hint arg
        def fill(self, sel, val): self.filled[sel] = val
        def select_option(self, sel, val): self.filled[sel] = val
        def dispatch_event(self, sel, ev): pass

    class _Driver:
        def __init__(self, page): self.page = page
        def _commit_field_events(self, page, sel): pass  # noqa

    class _Ctx:
        def __init__(self, page):
            self.runtime = SimpleNamespace(browser=_Driver(page))
            self._last_filled_selector = "#customer\\.firstName"

    # register form: city/state/zip left empty (server-validated, no HTML required) → swept
    fields = [
        {"selector": "#customer\\.address\\.city", "name": "customer.address.city", "type": "text", "options": []},
        {"selector": "#customer\\.address\\.state", "name": "customer.address.state", "type": "text", "options": []},
        {"selector": "#customer\\.ssn", "name": "customer.ssn", "type": "text", "options": []},
    ]
    page = _Page("http://x/parabank/register.htm", fields)
    n = _sweep_required_empty_fields(_Ctx(page))
    assert n == 3
    assert page.filled["#customer\\.address\\.city"] == "Test"

    # auth-unsafe URL (editUser) → sweep must skip entirely
    page2 = _Page("http://x/agilefant/editUser.action?userId=1", fields)
    assert _sweep_required_empty_fields(_Ctx(page2)) == 0
    assert page2.filled == {}


def test_sweep_reference_field_uses_real_id_from_pool_not_junk():
    """A foreign-key field (payee account) must be filled with a REAL id from the
    resource pool (producer→consumer reuse), and skipped — never "Test" — if the pool
    is empty, so billpay/transfer aren't submitted with a junk account number."""
    from strategies.form_ops import _sweep_required_empty_fields

    class _Page:
        def __init__(self, fields):
            self.url = "http://x/parabank/billpay.htm"
            self._fields = fields
            self.filled = {}
        def evaluate(self, _js, *a): return self._fields
        def fill(self, sel, val): self.filled[sel] = val
        def select_option(self, sel, val): self.filled[sel] = val
        def dispatch_event(self, sel, ev): pass

    class _Driver:
        def __init__(self, page): self.page = page
        def _commit_field_events(self, page, sel): pass  # noqa

    class _Ctx:
        def __init__(self, page, pool):
            self.runtime = SimpleNamespace(browser=_Driver(page))
            self._last_filled_selector = ""
            self._resource_id_pool = pool

    fields = [
        {"selector": "#payee\\.accountNumber", "name": "payee.accountNumber", "type": "text", "options": []},
        {"selector": "#payee\\.name", "name": "payee.name", "type": "text", "options": []},
    ]
    # pool has a real ACCOUNT id (produced earlier by filling an account <select>)
    page = _Page(fields)
    n = _sweep_required_empty_fields(_Ctx(page, {"ACCOUNT": ["13566"]}))
    assert page.filled["#payee\\.accountNumber"] == "13566"     # real id, not "Test"
    assert page.filled["#payee\\.name"] == "Test"               # non-reference → type value
    assert n == 2

    # empty pool → the account (FK) field is skipped, not filled with junk
    page2 = _Page(fields)
    _sweep_required_empty_fields(_Ctx(page2, {}))
    assert "#payee\\.accountNumber" not in page2.filled
    assert page2.filled.get("#payee\\.name") == "Test"


def test_confirm_field_detection_and_base_token():
    """Confirm/verify/repeat fields resolve to the right base concept so the pre-submit
    sync mirrors the base's FINAL value (fixes accountNumber vs verifyAccount mismatch)."""
    from strategies.form_ops import _is_confirm_key, _confirm_base_token
    assert _is_confirm_key("verifyaccount")
    assert _is_confirm_key("repeatedpassword")
    assert _is_confirm_key("confirmemail")
    assert not _is_confirm_key("payee.name")
    assert not _is_confirm_key("payee.accountnumber")   # base field, NOT a confirm
    assert _confirm_base_token("verifyaccount") == "account"
    assert _confirm_base_token("repeatedpassword") == "password"
    assert _confirm_base_token("confirmemail") == "email"
    # base matching: verifyAccount's token 'account' locates payee.accountNumber
    assert "account" in "payee.accountnumber"


def test_state_change_replay_requeues_visited_pages():
    """World-state-change replay: on a state transition, previously-visited pages are
    re-queued as coverage-evidence-gated revisit candidates (so evolved rendering gets
    re-executed); logout pages are excluded (revisiting them would end the session)."""
    from main import _state_transition_targets
    ctx = SimpleNamespace(
        aut_name="parabank",
        aut_url="http://localhost:3202/parabank",
        _visited_links={
            "http://localhost:3202/parabank/overview.htm",
            "http://localhost:3202/parabank/activity.htm",
            "http://localhost:3202/parabank/logout.htm",
        },
    )
    targets = _state_transition_targets(
        ctx, entity="account", kind="create",
        origin_url="http://localhost:3202/parabank/openaccount.htm",
        current_url="http://localhost:3202/parabank/openaccount.htm",
    )
    replay = [t for t in targets if t.get("reason") == "state_change_replay_visited_page"]
    urls = {t["url"] for t in replay}
    assert any("overview" in u for u in urls)          # data page re-queued
    assert any("activity" in u for u in urls)
    assert not any("logout" in u for u in urls)        # logout excluded (ends session)
    for t in replay:                                    # carry the coverage-evidence gate
        assert t.get("verification") == "state_transition_revisit"
        assert t.get("required_evidence") == "coverage"


def test_state_change_replay_change_detection_skips_unchanged():
    """Change-detection: a visited page whose observed ui_hash hasn't changed since it was
    last replayed is NOT re-queued again (targeted replay, not blind)."""
    from main import _state_transition_targets

    def _sn(url):
        return SimpleNamespace(url=url)
    site_map = SimpleNamespace(states={
        "h_overview": _sn("http://x/parabank/overview.htm"),
        "h_about": _sn("http://x/parabank/about.htm"),
    })
    ctx = SimpleNamespace(
        aut_name="parabank", aut_url="http://x/parabank",
        runtime=SimpleNamespace(site_map=site_map),
        _visited_links={"http://x/parabank/overview.htm", "http://x/parabank/about.htm"},
        _replay_requeue_hash={},
    )
    args = dict(entity="account", kind="create",
                origin_url="http://x/parabank/openaccount.htm",
                current_url="http://x/parabank/openaccount.htm")
    first = {t["url"] for t in _state_transition_targets(ctx, **args)
             if t.get("reason") == "state_change_replay_visited_page"}
    assert any("overview" in u for u in first)          # queued on first transition
    # second transition, SAME hashes → both pages already replayed at these hashes → skipped
    second = [t for t in _state_transition_targets(ctx, **args)
              if t.get("reason") == "state_change_replay_visited_page"]
    assert second == []                                  # nothing re-queued (unchanged)
    # overview's state evolved (new hash) → it becomes re-queable again
    site_map.states["h_overview2"] = _sn("http://x/parabank/overview.htm")
    del site_map.states["h_overview"]
    third = {t["url"] for t in _state_transition_targets(ctx, **args)
             if t.get("reason") == "state_change_replay_visited_page"}
    assert any("overview" in u for u in third)           # changed → re-queued
    assert not any("about" in u for u in third)          # unchanged → still skipped


def test_input_diversity_campaign_evidence_gated():
    """Phase B fires only with committed forms, and — the key discipline — retires a
    form the moment its rounds stop adding coverage (evidence-gated), never blindly
    re-clearing state. Kill switch disables it."""
    import os as _os
    from unittest.mock import patch
    from main import _try_input_diversity_campaign, _DIVERSITY_STALL_LIMIT

    class _Ctx:
        def __init__(self, committed, state=None, active="", cov=0.0):
            self._committed_write_urls = committed
            self._diversity_state = state or {}
            self._diversity_active = active
            self._diversity_exempt = set()
            self._filled_states = set()
            self._last_coverage_pct = cov

    p = SimpleNamespace(url="", form_fields=[])
    url = "http://x/openaccount.htm"

    # no committed forms → no campaign
    assert _try_input_diversity_campaign(_Ctx({}), p, {}) is None

    # kill switch → no campaign even with committed forms
    with patch.dict(_os.environ, {"INPUT_DIVERSITY": "0"}):
        assert _try_input_diversity_campaign(_Ctx({url: 3}), p, {}) is None

    # EVIDENCE GATE (feature is opt-in now; enable it for this case): last round on `url`
    # added NO coverage (cur == cov_at_start) and it is already one short of the stall
    # limit → this round tips it over → form retired (None), exemption dropped — WITHOUT
    # reaching the hard round cap.
    with patch.dict(_os.environ, {"INPUT_DIVERSITY": "1"}):
        st = {url: {"rounds": 1, "cov_at_start": 20.0, "stall": _DIVERSITY_STALL_LIMIT - 1}}
        ctx = _Ctx({url: 3}, state=st, active=url, cov=20.0)
        ctx._diversity_exempt.add(url)
        assert _try_input_diversity_campaign(ctx, p, {}) is None
        assert ctx._diversity_state[url]["stall"] >= _DIVERSITY_STALL_LIMIT   # counted the no-gain round
        assert url not in ctx._diversity_exempt                              # retired → exemption dropped


def test_form_error_signature_progress_vs_stall():
    """The persist-until-commit loop uses this to tell PROGRESS (signature changed →
    a different/next validation error) from STALL (same signature)."""
    from main import _form_error_signature

    def _p(msgs, has_errors=True):
        return SimpleNamespace(
            error_signals=[SimpleNamespace(message=m) for m in msgs],
            has_errors=has_errors,
        )

    # digits normalised → '$100' and '$50' are the same error CLASS (no progress)
    assert _form_error_signature(_p(["A minimum of $100 is required"])) == \
           _form_error_signature(_p(["A minimum of $50 is required"]))
    # a different validation error → different signature (progress)
    assert _form_error_signature(_p(["First name is required"])) != \
           _form_error_signature(_p(["Invalid account number"]))
    # order-independent + de-duplicated
    assert _form_error_signature(_p(["b err", "a err"])) == _form_error_signature(_p(["a err", "b err"]))
    # no explicit messages but has_errors → stable non-empty sig
    assert _form_error_signature(_p([], has_errors=True)) == "has_errors"
    # truly clean → empty
    assert _form_error_signature(_p([], has_errors=False)) == ""


def test_driver_executes_step_plan_in_order():
    driver = PlaywrightDriver(timeout_ms=3000, base_url="http://localhost:3204")
    page = _FakePage()
    driver._handles = SimpleNamespace(page=page)

    result = driver.execute_interaction_steps("#dynamictable-cell-2", "NewName", DYNTABLE_PLAN)

    assert result.success
    kinds = [o[0] for o in page.ops]
    # click anchor, await editor, fill editor, then commit events (via _commit_field_events) + blur
    assert kinds[0] == "eval"                       # click_anchor
    assert ("await", "input.dynamics-editor-element") in page.ops
    assert ("fill", "input.dynamics-editor-element", "NewName") in page.ops
    # blur op dispatches change+blur via eval_on_selector
    assert page.ops[-1][0] == "eval"


def test_context_refresh_scheduled_after_write_threshold(monkeypatch):
    """Graceful context refresh: the trigger counts at the commit ledger
    (_committed_write_urls) so EVERY write path is seen — form submits, widget
    edits, inline creates — not just the subset that reaches the state-transition
    recorder. Threshold schedules, the per-run cap stops further scheduling, and
    without the env flag nothing moves (default OFF)."""
    from main import _maybe_schedule_context_refresh
    monkeypatch.setenv("STATE_CHANGE_CONTEXT_REFRESH", "1")
    monkeypatch.setenv("CONTEXT_REFRESH_WRITE_THRESHOLD", "3")
    monkeypatch.setenv("CONTEXT_REFRESH_MAX", "1")
    monkeypatch.setenv("CONTEXT_REFRESH_MIN_TOTAL_WRITES", "0")   # isolate threshold logic
    monkeypatch.setenv("CONTEXT_REFRESH_MIN_ELAPSED_SEC", "0")

    def _ctx():
        return SimpleNamespace(
            _committed_write_urls={},
            _writes_since_ctx_refresh=0, _ctx_refresh_seen_writes=0,
            _context_refresh_count=0, _pending_context_refresh=False,
        )

    ctx = _ctx()
    # commits accumulate in the ledger across steps; the per-step diff drives the counter
    ctx._committed_write_urls = {"openaccount.htm": 2}
    _maybe_schedule_context_refresh(ctx)
    assert ctx._pending_context_refresh is False          # 2 < 3
    ctx._committed_write_urls = {"openaccount.htm": 2, "billpay.htm": 1}
    _maybe_schedule_context_refresh(ctx)
    assert ctx._pending_context_refresh is True           # 3 >= 3 → scheduled
    assert ctx._ctx_refresh_seen_writes == 3
    # explicit cap reached → more commits do not re-schedule (optional safety valve)
    ctx._pending_context_refresh = False
    ctx._context_refresh_count = 1
    ctx._committed_write_urls["transfer.htm"] = 5
    _maybe_schedule_context_refresh(ctx)
    assert ctx._pending_context_refresh is False
    # default = unlimited: proven resource production keeps earning refreshes —
    # the counter reset on each refresh makes the threshold itself the throttle
    monkeypatch.delenv("CONTEXT_REFRESH_MAX")
    ctx._writes_since_ctx_refresh = 0
    ctx._committed_write_urls["billpay.htm"] = 4    # +3 new writes
    _maybe_schedule_context_refresh(ctx)
    assert ctx._pending_context_refresh is True     # fires despite count=1 already done
    # default OFF: without the env flag the counter never moves
    monkeypatch.delenv("STATE_CHANGE_CONTEXT_REFRESH")
    ctx2 = _ctx()
    ctx2._committed_write_urls = {"openaccount.htm": 9}
    _maybe_schedule_context_refresh(ctx2)
    assert ctx2._writes_since_ctx_refresh == 0
    assert ctx2._pending_context_refresh is False


def test_context_refresh_performs_hard_reset_and_renavigates():
    """Executing a pending refresh drops the context via hard_reset_context (fresh
    cookies+cache → server re-renders evolved state), resets the write counter and
    the replay ui_hash memory, and re-enters the AUT root for the auth guard."""
    from main import _perform_context_refresh
    calls = []
    browser = SimpleNamespace(
        hard_reset_context=lambda: calls.append("reset"),
        execute=lambda cmd: calls.append(("navigate", cmd.params.get("url"))) or SimpleNamespace(success=True),
    )
    ctx = SimpleNamespace(
        aut_url="http://x/parabank",
        runtime=SimpleNamespace(browser=browser),
        _writes_since_ctx_refresh=5, _context_refresh_count=0,
        _replay_requeue_hash={"http://x/parabank/overview.htm": "h1"},
    )
    assert _perform_context_refresh(ctx, step=42) is True
    assert calls[0] == "reset"
    assert ("navigate", "http://x/parabank") in calls
    assert ctx._writes_since_ctx_refresh == 0
    assert ctx._context_refresh_count == 1
    assert ctx._replay_requeue_hash == {}       # fresh renders → replay can re-queue all
    # no hard_reset_context on the driver → graceful no-op
    ctx2 = SimpleNamespace(runtime=SimpleNamespace(browser=SimpleNamespace()), aut_url="http://x")
    from main import _perform_context_refresh as f
    assert f(ctx2, step=1) is False


def test_context_refresh_endgame_forced_harvest(monkeypatch):
    """Endgame harvest: with the run almost out of time, one final refresh is forced
    below the write threshold — but only with unharvested writes (evidence-gated,
    never blind), and only once."""
    import time as _t
    from main import _maybe_schedule_context_refresh
    monkeypatch.setenv("STATE_CHANGE_CONTEXT_REFRESH", "1")
    monkeypatch.setenv("CONTEXT_REFRESH_WRITE_THRESHOLD", "5")
    monkeypatch.setenv("CONTEXT_REFRESH_ENDGAME_MIN", "3")
    monkeypatch.setenv("TIMEOUT_MIN", "30")

    def _ctx(elapsed_min, writes):
        return SimpleNamespace(
            _committed_write_urls={"openaccount.htm": writes},
            _writes_since_ctx_refresh=0, _ctx_refresh_seen_writes=0,
            _context_refresh_count=0, _pending_context_refresh=False,
            _endgame_ctx_refresh_done=False,
            _run_start_time=_t.time() - elapsed_min * 60,
        )

    # plenty of time + below threshold → nothing scheduled
    ctx = _ctx(elapsed_min=10, writes=2)
    _maybe_schedule_context_refresh(ctx)
    assert ctx._pending_context_refresh is False
    # <3 min left with 2 unharvested writes → forced despite 2 < threshold 5
    ctx = _ctx(elapsed_min=28, writes=2)
    _maybe_schedule_context_refresh(ctx)
    assert ctx._pending_context_refresh is True
    assert ctx._endgame_ctx_refresh_done is True
    # one-shot: does not re-fire after being consumed
    ctx._pending_context_refresh = False
    _maybe_schedule_context_refresh(ctx)
    assert ctx._pending_context_refresh is False
    # no unharvested writes → no blind refresh even at endgame
    ctx = _ctx(elapsed_min=28, writes=0)
    _maybe_schedule_context_refresh(ctx)
    assert ctx._pending_context_refresh is False


def test_diversity_productive_round_drives_refresh(monkeypatch):
    """Diversity → refresh coupling: a productive input-diversity round (coverage grew
    on a varied/boundary input) counts toward a fresh-context harvest, and every
    DIVERSITY_REFRESH_ROUNDS productive rounds schedules one. A non-productive round
    (no coverage gain) does NOT — evidence-gated, never blind."""
    import main as _m
    monkeypatch.setenv("INPUT_DIVERSITY", "1")
    monkeypatch.setenv("STATE_CHANGE_CONTEXT_REFRESH", "1")
    monkeypatch.setenv("DIVERSITY_REFRESH_ROUNDS", "2")
    monkeypatch.setenv("DIVERSITY_EVIDENCE_GRACE_STEPS", "1")     # isolate coupling logic

    target = "http://x/parabank/openaccount.htm"

    def _ctx(cur_cov, cov_at_start):
        return SimpleNamespace(
            _committed_write_urls={target: 6},
            _diversity_state={target: {"rounds": 1, "cov_at_start": cov_at_start, "stall": 0}},
            _diversity_active=target,
            _diversity_exempt=set(),
            _diversity_productive_since_refresh=0,
            _pending_context_refresh=False,
            _last_coverage_pct=cur_cov,
            _filled_states=set(), _current_step=1,
            plan=[], runtime=SimpleNamespace(browser=SimpleNamespace(
                execute=lambda cmd: SimpleNamespace(success=True))),
        )
    p = SimpleNamespace(url=target, error_signals=[], has_errors=False, form_fields=[])

    # two consecutive PRODUCTIVE rounds (cov grew each time) → refresh scheduled on the 2nd
    ctx = _ctx(cur_cov=30.0, cov_at_start=28.0)
    _m._try_input_diversity_campaign(ctx, p, {})
    assert ctx._diversity_productive_since_refresh == 1
    assert ctx._pending_context_refresh is False
    ctx._last_coverage_pct = 31.0
    ctx._diversity_state[target]["cov_at_start"] = 30.0
    ctx._current_step = 2                                   # rounds happen on later steps
    _m._try_input_diversity_campaign(ctx, p, {})
    assert ctx._pending_context_refresh is True             # 2 productive rounds → harvest
    assert ctx._diversity_productive_since_refresh == 0     # counter reset on schedule

    # a NON-productive round (no coverage gain) does not accrue toward a refresh
    ctx2 = _ctx(cur_cov=28.0, cov_at_start=28.0)
    _m._try_input_diversity_campaign(ctx2, p, {})
    assert ctx2._diversity_productive_since_refresh == 0
    assert ctx2._pending_context_refresh is False


def test_diversity_scoped_rotation_override_not_whole_form_suppression(monkeypatch):
    """Q1 fix (scoped, not blunt): under an active input-diversity campaign the LLM is
    NOT blanket-suppressed on the form — other fields still get its valid/repair values
    so the submit reaches the target branch. The override is SCOPED to the number field
    being rotated: the eq-class rotation wins over an LLM value for THAT field only, and
    only under diversity. confirm_mirror is always respected."""
    def _sat_key(u):
        return (u or "").split("?")[0].split("#")[0].rstrip("/")

    def _under_diversity(url, diversity_active):
        k = _sat_key(url)
        return bool(k) and k == _sat_key(diversity_active)

    # the per-field rotation gate mirrored from form_ops (source, under_diversity) → allowed?
    def _rotation_allowed(source, under_diversity):
        blocked = "confirm_mirror" if source == "confirm_mirror" else (
            "llm" if (source == "llm" and not under_diversity) else "")
        return not blocked

    on_form = _under_diversity("http://x/parabank/openaccount.htm?ok=1",
                               "http://x/parabank/openaccount.htm")
    off_form = _under_diversity("http://x/parabank/billpay.htm",
                                "http://x/parabank/openaccount.htm")
    assert on_form and not off_form

    # under diversity: rule rotation overrides even an LLM-sourced numeric value
    assert _rotation_allowed(source="llm", under_diversity=True)
    # off diversity: LLM value is respected (rotation yields) — normal repair preserved
    assert not _rotation_allowed(source="llm", under_diversity=False)
    # a rule/default value rotates as usual
    assert _rotation_allowed(source="rule", under_diversity=False)
    # confirm-mirror fields never rotate (would break the mirrored pair), even in diversity
    assert not _rotation_allowed(source="confirm_mirror", under_diversity=True)

    # And verify the wiring: the LLM-escalation trigger must NOT be gated by diversity
    # (other fields keep their repair), while the rotation gate DOES carry the scoped
    # diversity override.
    import inspect, re
    from strategies import form_ops
    src = inspect.getsource(form_ops)
    escalate_block = re.search(r"_llm_escalate = \((.*?)\)", src, re.DOTALL)
    assert escalate_block and "_under_diversity" not in escalate_block.group(1)  # blunt gate gone
    assert "source == \"llm\" and not _under_diversity" in src                    # scoped override present


def test_committed_write_forces_state_changed_for_replay():
    """Q2 fix: a submit that grew the commit ledger forces state_changed=True even when
    the page fingerprint is unchanged, so the genuine world-state mutation drives the
    replay/state-transition subsystem (not just the refresh counter)."""
    # The effective flag computed at the call site in testing._handle_post_submit_success
    def _effective(state_changed, last_submit_committed):
        return bool(state_changed) or bool(last_submit_committed)

    # fingerprint says "unchanged" but a write committed → treated as a state change
    assert _effective(state_changed=False, last_submit_committed=True) is True
    # genuinely no change and no commit → still False (no blind replay)
    assert _effective(state_changed=False, last_submit_committed=False) is False
    # normal page-changing submit stays True
    assert _effective(state_changed=True, last_submit_committed=False) is True

    # verify the guard is wired into the real success handler
    import inspect
    from strategies import testing
    src = inspect.getsource(testing._handle_post_submit_success)
    assert "_last_submit_committed" in src and "_effective_state_changed" in src


def test_boundary_probe_values_from_error_messages():
    """Dynamic ISP refinement: validation messages name the partition boundaries —
    extract each number and probe below/at/above it. No guessing, no per-AUT tables."""
    from strategies.form_ops import _boundary_probe_values
    vals = _boundary_probe_values(["A minimum of $100 is required."])
    assert vals[:3] == ["99", "100", "101"]           # below / at / above
    vals2 = _boundary_probe_values(["Amount must be between 10 and 500."])
    assert "9" in vals2 and "11" in vals2             # around the lower bound
    assert len(vals2) <= 6                            # fan-out bounded
    assert _boundary_probe_values([]) == []
    assert _boundary_probe_values(["no numbers here"]) == []


def test_rich_number_classes_under_diversity():
    """Better ISP: under diversity an amount field gets the full partition set —
    error-derived boundaries FIRST (most informative), then sign/zero/precision, then
    a type-violation probe only for legacy text inputs (a strict <input type=number>
    would swallow 'abc' client-side). Normal retries keep the stable 3-class baseline."""
    from strategies.form_ops import _number_equivalence_classes
    ff = SimpleNamespace(semantic_role="UNKNOWN", name="amount", label="Amount",
                         placeholder="", selector="#amount")
    base = _number_equivalence_classes(ff)
    assert base == ["100", "1000000", "1"]            # non-diversity baseline unchanged
    rich = _number_equivalence_classes(
        ff, rich=True, error_texts=["A minimum of $100 is required."], html_type="text")
    assert rich[0] == "100"                           # happy path still first
    assert rich[1:4] == ["99", "101", "1000000"] or rich[1] == "99"   # boundaries right after base
    for v in ("0", "-1", "0.01", "abc"):
        assert v in rich                              # sign/zero/precision/type-violation
    strict = _number_equivalence_classes(ff, rich=True, html_type="number")
    assert "abc" not in strict                        # type=number swallows it client-side


def test_eq_rotate_outranks_store_reuse():
    """A deliberate partition probe must not be silently reverted by the field-value
    store's 'higher-confidence' repair values (the rank-1 hole that would have made
    every rotated value revert to the stored llm/vault value)."""
    from strategies.form_ops import _FIELD_SOURCE_RANK
    assert _FIELD_SOURCE_RANK.get("eq_rotate", 0) >= _FIELD_SOURCE_RANK["llm"]
    assert _FIELD_SOURCE_RANK.get("resource_reuse", 0) >= _FIELD_SOURCE_RANK["store_reuse"]


def test_numeric_rotation_gates_on_semantic_role_not_html_type():
    """Legacy apps (parabank JSP) render numeric fields as <input type='text'> — the
    perception assigns semantic_role=NUMBER but field_type stays 'text'. Gating the
    eq-class rotation on the HTML type alone left the whole subsystem dead there
    (0 EqRotate / 0 DynNumber across entire runs). The branch must accept either."""
    def _enters_number_branch(field_type, semantic_role):
        return field_type == "number" or str(semantic_role or "").upper() == "NUMBER"

    assert _enters_number_branch("text", "NUMBER")       # parabank #amount (the fix)
    assert _enters_number_branch("number", "UNKNOWN")    # real <input type=number>
    assert not _enters_number_branch("text", "USERNAME") # non-numeric text untouched

    # and the live branch carries the semantic gate
    import inspect
    from strategies import form_ops
    src = inspect.getsource(form_ops)
    assert 'semantic_role", "")).upper() == "NUMBER"' in src


def test_document_form_post_is_captured_as_write():
    """Classic full-page form POSTs (parabank admin.htm, any legacy JSP app) are
    document navigations, not xhr/fetch — the capture filter must include mutating
    document requests or every such submit is judged a silent no-op."""
    import threading
    from infrastructure.browser_drivers import PlaywrightDriver
    d = object.__new__(PlaywrightDriver)
    d._lock = threading.Lock()
    d._captured_requests = []
    def _req(rtype, method, url="http://x/parabank/admin.htm"):
        return SimpleNamespace(resource_type=rtype, method=method, url=url)
    d._on_request(_req("document", "POST"))
    d._on_request(_req("document", "GET"))
    d._on_request(_req("xhr", "POST"))
    kinds = [(r.resource_type, r.method) for r in d._captured_requests]
    assert ("document", "POST") in kinds and ("document", "GET") not in kinds
    from strategies.form_ops import _is_save_request
    assert _is_save_request(d._captured_requests[0])


def test_auth_writes_never_enter_commit_ledger():
    """Login POST filtered at request level; a write firing while STANDING on an auth
    page is not keyed into the ledger; register still counts (creates a customer)."""
    from strategies.form_ops import _record_submit_write_effect
    def _fx(url):
        return SimpleNamespace(extra={"api_requests": [
            SimpleNamespace(method="POST", url=url, resource_type="document")]})
    def _ctx(page_url):
        return SimpleNamespace(
            _committed_write_urls={}, _last_submit_committed=None,
            _last_submit_write_effects=[], _pending_enum_payload={},
            _committed_enum_payload={}, results_dir=None,
            runtime=SimpleNamespace(browser=SimpleNamespace(
                page=SimpleNamespace(url=page_url))))
    ctx = _ctx("http://x/parabank/login.htm")
    _record_submit_write_effect(ctx, from_result=_fx("http://x/parabank/login.htm"))
    assert ctx._last_submit_committed is False
    ctx2 = _ctx("http://x/parabank/login.htm")
    _record_submit_write_effect(ctx2, from_result=_fx("http://x/parabank/services_proxy/bank/createAccount"))
    assert ctx2._last_submit_committed is True
    assert not any("login" in k for k in ctx2._committed_write_urls)
    ctx3 = _ctx("http://x/parabank/register.htm")
    _record_submit_write_effect(ctx3, from_result=_fx("http://x/parabank/register.htm"))
    assert ctx3._last_submit_committed is True


def test_config_mode_switch_and_entity_id_discriminator(monkeypatch):
    """Symbolic enum delta (loanProcessor jms→ws) on a committed form = mode switch:
    other forms' saturation resets + fresh context scheduled. Entity-id deltas
    (fromAccountId 13344→13455) are data changes — no reaction. Default OFF."""
    from strategies.form_ops import _detect_config_mode_switch
    monkeypatch.setenv("CONFIG_SWITCH_RESATURATION", "1")
    admin = "http://x/parabank/admin.htm"; other = "http://x/parabank/transfer.htm"
    ctx = SimpleNamespace(
        _committed_write_urls={admin: 1, other: 3},
        _pending_enum_payload={admin: {"#loanProcessor": "jms"}},
        _committed_enum_payload={}, _pending_context_refresh=False,
        _ctx_refresh_seen_writes=4)
    _detect_config_mode_switch(ctx, admin)                    # baseline
    _detect_config_mode_switch(ctx, admin)                    # same value
    assert ctx._pending_context_refresh is False
    ctx._pending_enum_payload[admin] = {"#loanProcessor": "ws"}
    _detect_config_mode_switch(ctx, admin)
    assert ctx._pending_context_refresh is True
    assert ctx._committed_write_urls[other] == 0
    ctx._pending_context_refresh = False; ctx._committed_write_urls[other] = 3
    ctx._pending_enum_payload[other] = {"#fromAccountId": "13344"}
    _detect_config_mode_switch(ctx, other)
    ctx._pending_enum_payload[other] = {"#fromAccountId": "13455"}
    _detect_config_mode_switch(ctx, other)
    assert ctx._pending_context_refresh is False              # entity-id: data, not mode
    monkeypatch.delenv("CONFIG_SWITCH_RESATURATION")
    ctx._pending_enum_payload[admin] = {"#loanProcessor": "jdbc"}
    _detect_config_mode_switch(ctx, admin)
    assert ctx._pending_context_refresh is False


def test_diversity_landing_handshake_register_exclusion_and_grace(monkeypatch):
    """Landing handshake: navigate sets _diversity_expect_target so the top-of-step
    hook claims the arrival for the round (fixes '表還沒填就走'). Register never
    targeted. Evidence-lag grace: a round is only judged >= grace steps after it
    started, so slow coverage can land before the form is retired."""
    import main as _m
    monkeypatch.setenv("INPUT_DIVERSITY", "1")
    monkeypatch.setenv("DIVERSITY_EVIDENCE_GRACE_STEPS", "3")
    reg = "http://x/parabank/register.htm"; form = "http://x/parabank/billpay.htm"
    ctx = SimpleNamespace(
        _committed_write_urls={reg: 9, form: 2},
        _diversity_state={}, _diversity_active="", _diversity_exempt=set(),
        _diversity_nav_attempts={}, _diversity_expect_target="",
        _diversity_productive_since_refresh=0, _pending_context_refresh=False,
        _last_coverage_pct=20.0, _filled_states=set(), plan=[],
        enable_plantree=False, results_dir=None, _current_step=50,
        runtime=SimpleNamespace(browser=SimpleNamespace(
            execute=lambda cmd: SimpleNamespace(success=True))))
    off = SimpleNamespace(url="http://x/parabank/overview.htm",
                          error_signals=[], has_errors=False, form_fields=[])
    on = SimpleNamespace(url=form, error_signals=[], has_errors=False, form_fields=[])
    _m._try_input_diversity_campaign(ctx, off, {})
    assert ctx._diversity_expect_target == form               # register skipped
    ctx._current_step = 51
    _m._try_input_diversity_campaign(ctx, on, {})             # landing → round 1
    assert ctx._diversity_state[form]["rounds"] == 1
    assert ctx._diversity_nav_attempts[form] == 0
    _m._try_input_diversity_campaign(ctx, on, {})             # same-step re-entry
    assert ctx._diversity_state[form]["rounds"] == 1          # idempotent
    ctx._current_step = 52
    _m._try_input_diversity_campaign(ctx, on, {})             # within grace (52-51<3)
    assert ctx._diversity_state[form]["rounds"] == 1          # not judged, no round
    assert ctx._diversity_state[form]["stall"] == 0           # ← the lag fix
    ctx._current_step = 54
    _m._try_input_diversity_campaign(ctx, on, {})             # past grace → judged+round 2
    assert ctx._diversity_state[form]["rounds"] == 2
    assert ctx._diversity_state[form]["stall"] == 1           # judged once, no gain


def test_context_refresh_richness_gate(monkeypatch):
    """Scheduled refreshes hold until the world state is rich enough (total commits +
    warm-up time): fresh render of an empty world pays re-login for nothing."""
    import time as _t
    from main import _maybe_schedule_context_refresh
    monkeypatch.setenv("STATE_CHANGE_CONTEXT_REFRESH", "1")
    monkeypatch.setenv("CONTEXT_REFRESH_WRITE_THRESHOLD", "5")
    monkeypatch.setenv("CONTEXT_REFRESH_MIN_TOTAL_WRITES", "10")
    monkeypatch.setenv("CONTEXT_REFRESH_MIN_ELAPSED_SEC", "240")
    def _ctx(total, elapsed):
        return SimpleNamespace(
            _committed_write_urls={"a": total},
            _writes_since_ctx_refresh=0, _ctx_refresh_seen_writes=0,
            _context_refresh_count=0, _pending_context_refresh=False,
            _endgame_ctx_refresh_done=True,   # isolate the scheduled path
            _run_start_time=_t.time() - elapsed)
    ctx = _ctx(total=8, elapsed=600)          # threshold met (8>=5) but world too poor
    _maybe_schedule_context_refresh(ctx)
    assert ctx._pending_context_refresh is False
    ctx = _ctx(total=12, elapsed=60)          # rich but not warmed up
    _maybe_schedule_context_refresh(ctx)
    assert ctx._pending_context_refresh is False
    ctx = _ctx(total=12, elapsed=600)         # rich + warm → schedules
    _maybe_schedule_context_refresh(ctx)
    assert ctx._pending_context_refresh is True


def test_config_form_round_survives_via_enum_variation(monkeypatch):
    """Config-form evidence: a mode switch pays off indirectly, so a round that
    successfully VARIED the committed enum value (loanProcessor funds→jms) counts as
    productive even with zero immediate coverage gain — the option sweep survives to
    rotate through every mode and feed ConfigSwitch. A round with neither coverage
    nor a new enum value still stalls."""
    import main as _m
    monkeypatch.setenv("INPUT_DIVERSITY", "1")
    monkeypatch.setenv("DIVERSITY_EVIDENCE_GRACE_STEPS", "1")
    admin = "http://x/parabank/admin.htm"
    ctx = SimpleNamespace(
        _committed_write_urls={admin: 2},
        _diversity_state={admin: {"rounds": 1, "cov_at_start": 20.0, "stall": 0,
                                  "last_round_step": 1}},
        _diversity_active=admin, _diversity_exempt=set(),
        _diversity_nav_attempts={}, _diversity_expect_target="",
        _diversity_productive_since_refresh=0, _pending_context_refresh=False,
        _committed_enum_payload={admin: {"#loanProcessor": "funds"}},
        _last_coverage_pct=20.0,        # never grows in this test
        _filled_states=set(), plan=[], enable_plantree=False, results_dir=None,
        _current_step=10,
        runtime=SimpleNamespace(browser=SimpleNamespace(
            execute=lambda cmd: SimpleNamespace(success=True))))
    on = SimpleNamespace(url=admin, error_signals=[], has_errors=False, form_fields=[])
    st = ctx._diversity_state[admin]
    _m._try_input_diversity_campaign(ctx, on, {})     # judgment 1: baseline snapshot
    assert st["stall"] == 1                           # no cov, no known variation yet
    ctx._committed_enum_payload[admin] = {"#loanProcessor": "jms"}   # sweep varied it
    ctx._current_step = 20
    _m._try_input_diversity_campaign(ctx, on, {})
    assert st["stall"] == 0                           # enum varied → survives
    ctx._current_step = 30                            # nothing new this round
    _m._try_input_diversity_campaign(ctx, on, {})
    assert st["stall"] == 1                           # genuinely stalled again


def test_diversity_pauses_on_auth_wall(monkeypatch):
    """Refresh × diversity trampling fix (0809 run): after a context refresh drops the
    session, protected URLs render the LOGIN form — the campaign must neither start
    nor judge a round there (it would burn rounds on username/password fills). It
    simply waits; the auth guard re-logs in and the campaign resumes."""
    import main as _m
    monkeypatch.setenv("INPUT_DIVERSITY", "1")
    form = "http://x/parabank/admin.htm"
    ctx = SimpleNamespace(
        _committed_write_urls={form: 2},
        _diversity_state={form: {"rounds": 1, "cov_at_start": 20.0, "stall": 1,
                                 "last_round_step": 1, "enum_at_judge": {}}},
        _diversity_active=form, _diversity_exempt=set(),
        _diversity_nav_attempts={}, _diversity_expect_target="",
        _diversity_productive_since_refresh=0, _pending_context_refresh=False,
        _committed_enum_payload={}, _last_coverage_pct=20.0,
        _filled_states=set(), plan=[], enable_plantree=False, results_dir=None,
        _current_step=10,
        runtime=SimpleNamespace(browser=SimpleNamespace(
            execute=lambda cmd: SimpleNamespace(success=True))))
    # logged-out: the target URL shows the login form
    login_wall = SimpleNamespace(url=form, page_type=_m.PageType.LOGIN_FORM,
                                 error_signals=[], has_errors=False, form_fields=[],
                                 has_login_form=True)
    st = ctx._diversity_state[form]
    r = _m._try_input_diversity_campaign(ctx, login_wall, {})
    assert r is None
    assert st["rounds"] == 1 and st["stall"] == 1     # nothing consumed, nothing judged


def test_context_refresh_endgame_only_suppresses_scheduled(monkeypatch):
    """Endgame-only mode: mid-run scheduled refreshes are suppressed (net-negative
    re-login churn on parabank) but the write counters still advance so the single
    end-of-run harvest fires normally."""
    import time as _t
    from main import _maybe_schedule_context_refresh
    monkeypatch.setenv("STATE_CHANGE_CONTEXT_REFRESH", "1")
    monkeypatch.setenv("CONTEXT_REFRESH_ENDGAME_ONLY", "1")
    monkeypatch.setenv("CONTEXT_REFRESH_WRITE_THRESHOLD", "3")
    monkeypatch.setenv("CONTEXT_REFRESH_MIN_TOTAL_WRITES", "0")
    monkeypatch.setenv("CONTEXT_REFRESH_MIN_ELAPSED_SEC", "0")
    monkeypatch.setenv("CONTEXT_REFRESH_ENDGAME_MIN", "3")
    monkeypatch.setenv("TIMEOUT_MIN", "30")
    def _ctx(elapsed_min, total):
        return SimpleNamespace(
            _committed_write_urls={"a": total},
            _writes_since_ctx_refresh=0, _ctx_refresh_seen_writes=0,
            _context_refresh_count=0, _pending_context_refresh=False,
            _diversity_productive_since_refresh=0, _endgame_ctx_refresh_done=False,
            _run_start_time=_t.time() - elapsed_min * 60)
    # mid-run, threshold met: scheduled refresh must NOT fire, but counter advances
    ctx = _ctx(elapsed_min=10, total=9)
    _maybe_schedule_context_refresh(ctx)
    assert ctx._pending_context_refresh is False
    assert ctx._writes_since_ctx_refresh == 9        # counter still tracked
    # endgame window with unharvested writes: the single harvest DOES fire
    ctx2 = _ctx(elapsed_min=28, total=9)
    _maybe_schedule_context_refresh(ctx2)
    assert ctx2._pending_context_refresh is True
    assert ctx2._endgame_ctx_refresh_done is True


def test_context_refresh_relands_on_post_login_page():
    """After a refresh drops the session, the agent re-lands on the first post-login
    page (the richest render) once re-authenticated — the target is captured and
    stashed on _reland_after_login for the main loop to honor."""
    from main import _perform_context_refresh
    calls = []
    browser = SimpleNamespace(
        hard_reset_context=lambda: calls.append("reset"),
        execute=lambda cmd: calls.append(("nav", cmd.params.get("url"))) or SimpleNamespace(success=True))
    ctx = SimpleNamespace(
        aut_url="http://x/parabank", runtime=SimpleNamespace(browser=browser),
        _writes_since_ctx_refresh=5, _context_refresh_count=0,
        _diversity_productive_since_refresh=0, _replay_requeue_hash={},
        _post_login_landing_url="http://x/parabank/overview.htm", _reland_after_login="")
    assert _perform_context_refresh(ctx, step=42) is True
    assert calls[0] == "reset"
    assert ("nav", "http://x/parabank") in calls              # root first → login wall
    assert ctx._reland_after_login == "http://x/parabank/overview.htm"   # re-land queued


def test_coverage_aware_write_saturation(monkeypatch):
    """Coverage-aware saturation (07-08): a form saturates only after N consecutive
    commits add NO line coverage — not a raw count. A still-productive form (each commit
    grows coverage) never saturates; a spent one (parabank 2nd createAccount) does.
    Generalizes across AUTs with no per-form tuning."""
    import main as _m
    monkeypatch.setenv("WRITE_SATURATION_GATE", "1")
    url = "http://x/parabank/openaccount.htm"
    key = _m._write_saturation_key(url)
    ctx = SimpleNamespace(_committed_write_urls={}, _diversity_exempt=set(),
                          _write_cov_progress={})
    # no commits yet → not saturated
    assert _m._is_write_saturated(ctx, url, limit=2) is False
    # 3 productive commits (coverage grew each) → still not saturated
    ctx._write_cov_progress[key] = {"no_gain": 0, "cov_at_gain": 30.0}
    assert _m._is_write_saturated(ctx, url, limit=2) is False
    # 2 consecutive no-gain commits → saturated
    ctx._write_cov_progress[key] = {"no_gain": 2, "cov_at_gain": 30.0}
    assert _m._is_write_saturated(ctx, url, limit=2) is True
    # 1 no-gain is below the limit
    ctx._write_cov_progress[key] = {"no_gain": 1, "cov_at_gain": 30.0}
    assert _m._is_write_saturated(ctx, url, limit=2) is False
    # diversity-exempt form never saturates
    ctx._write_cov_progress[key] = {"no_gain": 9, "cov_at_gain": 30.0}
    ctx._diversity_exempt = {key}
    assert _m._is_write_saturated(ctx, url, limit=2) is False
    # gate off → never saturates
    ctx._diversity_exempt = set()
    monkeypatch.setenv("WRITE_SATURATION_GATE", "0")
    assert _m._is_write_saturated(ctx, url, limit=2) is False
    # count-mode restores raw-count behaviour
    monkeypatch.setenv("WRITE_SATURATION_GATE", "1")
    monkeypatch.setenv("WRITE_SATURATION_COUNT_MODE", "1")
    ctx._write_cov_progress = {}
    ctx._committed_write_urls[key] = 2
    assert _m._is_write_saturated(ctx, url, limit=2) is True


def test_endgame_replay_enqueues_visited_pages_in_final_window(monkeypatch):
    """Endgame replay is a fixed end-of-run sweep (not event-driven): once the run is in
    the final REPLAY_ENDGAME_MIN window it queues every visited data page (skipping
    auth/logout/current) for a one-shot re-render. Outside the window nothing queues;
    it fires only once."""
    import time as _t
    import main as _m
    monkeypatch.setenv("STATE_CHANGE_REPLAY_ENDGAME", "1")
    monkeypatch.setenv("REPLAY_ENDGAME_MIN", "8")
    monkeypatch.setenv("TIMEOUT_MIN", "60")
    def _ctx(elapsed_min):
        return SimpleNamespace(
            _visited_links={
                "http://x/agilefant/editProduct.action?productId=5",
                "http://x/agilefant/backlog.action?id=3",
                "http://x/agilefant/login.jsp",         # auth → skipped
                "http://x/agilefant/j_spring_security_logout",  # logout → skipped
                "http://x/agilefant/dashboard.action",  # == current → skipped
            },
            _last_good_url="http://x/agilefant/dashboard.action",
            _endgame_replay_done=False, _endgame_replay_queue=[],
            _run_start_time=_t.time() - elapsed_min * 60)
    # plenty of time left → nothing enqueued
    ctx = _ctx(elapsed_min=30)
    _m._maybe_enqueue_endgame_replay(ctx)
    assert ctx._endgame_replay_queue == [] and ctx._endgame_replay_done is False
    # inside the final 8 min → sweep queued, auth/logout/current excluded
    ctx = _ctx(elapsed_min=53)
    _m._maybe_enqueue_endgame_replay(ctx)
    assert ctx._endgame_replay_done is True
    q = ctx._endgame_replay_queue
    assert any("editProduct" in u for u in q) and any("backlog" in u for u in q)
    assert not any("login" in u or "logout" in u or "dashboard" in u for u in q)
    # one-shot: a second call does not re-enqueue
    ctx._endgame_replay_queue = []
    _m._maybe_enqueue_endgame_replay(ctx)
    assert ctx._endgame_replay_queue == []
    # kill switch
    monkeypatch.setenv("STATE_CHANGE_REPLAY_ENDGAME", "0")
    ctx2 = _ctx(elapsed_min=55)
    _m._maybe_enqueue_endgame_replay(ctx2)
    assert ctx2._endgame_replay_done is False


def test_register_window_startgame_gate(monkeypatch):
    """Pre-login registration window: active only in the first REGISTER_WINDOW_MIN
    minutes and before auth; closes on timeout, on authentication, and after the
    re-fill cap (so a broken register form can't eat the whole window)."""
    import time as _t
    import main as _m
    monkeypatch.setenv("REGISTER_WINDOW", "1")
    monkeypatch.setenv("REGISTER_WINDOW_MIN", "3")
    monkeypatch.setenv("REGISTER_WINDOW_MAX_REFILLS", "12")
    def _ctx(elapsed_min, authed=False, refills=0):
        return SimpleNamespace(
            _has_authenticated=authed, _register_window_refills=refills,
            _run_start_time=_t.time() - elapsed_min * 60)
    assert _m._in_register_window(_ctx(1)) is True            # inside window
    assert _m._in_register_window(_ctx(5)) is False           # past 3 min
    assert _m._in_register_window(_ctx(1, authed=True)) is False   # already logged in
    assert _m._in_register_window(_ctx(1, refills=12)) is False    # re-fill cap hit
    # kill switch
    monkeypatch.setenv("REGISTER_WINDOW", "0")
    assert _m._in_register_window(_ctx(1)) is False


def test_context_refresh_resets_login_guard_for_reauth():
    """After a fresh context drops the session, the login guards reset so the post-
    refresh re-auth is not blocked by 'already attempted'."""
    from main import _perform_context_refresh
    browser = SimpleNamespace(
        hard_reset_context=lambda: None,
        execute=lambda cmd: SimpleNamespace(success=True))
    ctx = SimpleNamespace(
        aut_url="http://x/parabank", runtime=SimpleNamespace(browser=browser),
        _writes_since_ctx_refresh=5, _context_refresh_count=0,
        _diversity_productive_since_refresh=0, _replay_requeue_hash={},
        _post_login_landing_url="", _reland_after_login="",
        _vault_login_attempted=True, _forced_login_attempts=6)
    assert _perform_context_refresh(ctx, step=10) is True
    assert ctx._vault_login_attempted is False       # guard cleared → re-auth can run
    assert ctx._forced_login_attempts == 0


def test_online_attention_broad_drops_form_focus_only():
    """online-attention-broad = online-attention with form focus off: REGISTER_WINDOW +
    stuck-form/large-form-first guards OFF, everything else (LLM planning, coverage-aware
    saturation, endgame replay/refresh) identical — a clean A/B on form focus."""
    from parallel_env import make_common_env, build_run_spec_for_aut
    common = make_common_env(rule_min=10, planning_min=10, deep_min=10, max_steps=99997,
                             headed=False, enable_seed_urls=False)
    def _env(prof):
        return build_run_spec_for_aut(aut_name="parabank", env=dict(common), profile=prof).get("env", {})
    a = _env("online-attention")
    b = _env("online-attention-broad")
    # form-focus submit guards differ
    assert a["ENABLE_STUCK_FORM_SUBMIT_GUARD"] == "1" and b["ENABLE_STUCK_FORM_SUBMIT_GUARD"] == "0"
    assert a["ENABLE_LARGE_FORM_SUBMIT_FIRST"] == "1" and b["ENABLE_LARGE_FORM_SUBMIT_FIRST"] == "0"
    assert a["FORM_FOCUS"] == "1" and b["FORM_FOCUS"] == "0"
    # registration window ON in BOTH
    assert a["REGISTER_WINDOW"] == "1" and b["REGISTER_WINDOW"] == "1"
    # everything else identical
    for k in ("REGISTER_WINDOW", "LLM_PLANNING", "WRITE_SATURATION_GATE",
              "STATE_CHANGE_REPLAY_ENDGAME", "CONTEXT_REFRESH_ENDGAME_ONLY",
              "ENABLE_STATE_TRANSITION_AWARENESS"):
        assert a.get(k) == b.get(k), f"{k} should match: {a.get(k)} vs {b.get(k)}"
    # FORM_FOCUS=0 on the base profile drops the guards but KEEPS the registration window
    c = build_run_spec_for_aut(aut_name="parabank",
                               env={**common, "FORM_FOCUS": "0"}, profile="online-attention").get("env", {})
    assert c["FORM_FOCUS"] == "0" and c["ENABLE_STUCK_FORM_SUBMIT_GUARD"] == "0"
    assert c["REGISTER_WINDOW"] == "1"


def test_register_window_suppresses_early_login(monkeypatch):
    """Register-window priority: vault login is deferred while the window is active so
    registration runs first (the whole point). The unconditional-login call site is
    exempt (it only fires once the window is closed)."""
    import time as _t
    import main as _m
    monkeypatch.setenv("REGISTER_WINDOW", "1")
    monkeypatch.setenv("REGISTER_WINDOW_MIN", "3")
    def _ctx(elapsed_min):
        return SimpleNamespace(
            _has_authenticated=False, _register_window_refills=0,
            _run_start_time=_t.time() - elapsed_min * 60,
            enable_vault_credentials=True, _vault_login_attempted=False, vault=None)
    # inside the window: normal vault fallback is deferred
    ctx = _ctx(1)
    assert _m._try_vault_login_fallback(ctx, SimpleNamespace(url="http://x/login"),
                                        reason="no_registration_found") is False
    assert ctx._vault_login_attempted is False   # not consumed — just deferred
    # the unconditional-login call site is exempt (reaches the real logic; no vault → False)
    ctx2 = _ctx(1)
    _m._try_vault_login_fallback(ctx2, SimpleNamespace(url="http://x/login"),
                                 reason="unconditional_login_on_login_page")
    # past the window: normal fallback proceeds (no vault configured → returns False but runs)
    ctx3 = _ctx(5)
    _m._try_vault_login_fallback(ctx3, SimpleNamespace(url="http://x/login"),
                                 reason="no_registration_found")


def test_auth_bootstrap_skipped_when_register_window_configured(monkeypatch):
    """The pre-seed auth-bootstrap must not pre-authenticate when the registration
    window is enabled — that set _has_authenticated before step 1 and killed the window
    (createCustomer stayed 0). _register_window_configured is env-only (usable before
    _run_start_time exists)."""
    import main as _m
    monkeypatch.setenv("REGISTER_WINDOW", "1")
    assert _m._register_window_configured() is True
    monkeypatch.setenv("REGISTER_WINDOW", "0")
    assert _m._register_window_configured() is False
    monkeypatch.delenv("REGISTER_WINDOW")
    assert _m._register_window_configured() is False


def test_role_cycle_allowed_for_every_aut(monkeypatch):
    """Role cycling must not depend on which application is under test.

    It was gadael-only (with ROLE_CYCLE_GENERAL=1 as the opt-in for anything
    else) purely because gadael was wired up first — the switch itself is
    generic and self-gates on the credential vault actually holding another
    role, so a name test only denied every other AUT a strong refresh.
    """
    import main as _m

    def _ctx(aut):
        return SimpleNamespace(aut_name=aut)

    monkeypatch.delenv("ROLE_CYCLE_GENERAL", raising=False)
    for aut in ("gadael", "parabank", "agilefant", "some-unseen-app", ""):
        assert _m._role_cycle_aut_allowed(_ctx(aut)) is True, aut

    # Still switchable off, and off for everyone equally.
    monkeypatch.setenv("ROLE_CYCLE_GENERAL", "0")
    for aut in ("gadael", "parabank"):
        assert _m._role_cycle_aut_allowed(_ctx(aut)) is False, aut


def test_three_online_attention_variants_distinct():
    """Three buttons form a clean ladder: online-attention (form-focus on) →
    -broad (form-focus off) → -broad+role (form-focus off + role cycling). Each step
    changes exactly one dimension; everything else identical."""
    from launcher import KEY_ABLATION_PRESETS
    from parallel_env import make_common_env, build_run_spec_for_aut
    assert "online-attention-broad+role" in KEY_ABLATION_PRESETS
    c = make_common_env(rule_min=60, planning_min=0, deep_min=0, max_steps=99997,
                        headed=False, enable_seed_urls=False)
    def _e(p):
        return build_run_spec_for_aut(aut_name="parabank", env=dict(c), profile=p).get("env", {})
    base, broad, role = _e("online-attention"), _e("online-attention-broad"), _e("online-attention-broad+role")
    # base → broad: only form focus changes
    assert base["FORM_FOCUS"] == "1" and broad["FORM_FOCUS"] == "0"
    assert base["ENABLE_STUCK_FORM_SUBMIT_GUARD"] == "1" and broad["ENABLE_STUCK_FORM_SUBMIT_GUARD"] == "0"
    # broad → +role: only role cycling changes
    assert broad.get("ROLE_CYCLE_GENERAL") in (None, "0") and role.get("ROLE_CYCLE_GENERAL") == "1"
    assert broad["FORM_FOCUS"] == role["FORM_FOCUS"] == "0"
    # registration window + saturation identical across all three
    for k in ("REGISTER_WINDOW", "WRITE_SATURATION_GATE", "LLM_PLANNING", "STATE_CHANGE_REPLAY_ENDGAME"):
        assert base.get(k) == broad.get(k) == role.get(k), f"{k} should match across variants"


def test_online_attention_config_variant():
    """online-attention-broad+config = broad + config-mode-switch (admin.htm parallel
    implementation stacks). Distinct from +role; both are broad with one extra lever."""
    from launcher import KEY_ABLATION_PRESETS
    from parallel_env import make_common_env, build_run_spec_for_aut
    assert "online-attention-broad+config" in KEY_ABLATION_PRESETS
    c = make_common_env(rule_min=60, planning_min=0, deep_min=0, max_steps=99997,
                        headed=False, enable_seed_urls=False)
    def _e(p):
        return build_run_spec_for_aut(aut_name="parabank", env=dict(c), profile=p).get("env", {})
    broad, role, config = _e("online-attention-broad"), _e("online-attention-broad+role"), _e("online-attention-broad+config")
    # config lever on only in +config
    assert broad.get("CONFIG_SWITCH_RESATURATION") in (None, "0")
    assert role.get("CONFIG_SWITCH_RESATURATION") in (None, "0")
    assert config.get("CONFIG_SWITCH_RESATURATION") == "1"
    # +config does NOT turn on role cycling, +role does NOT turn on config — orthogonal
    assert config.get("ROLE_CYCLE_GENERAL") in (None, "0")
    assert role.get("ROLE_CYCLE_GENERAL") == "1"
    # both are broad (form focus off), same base
    assert config["FORM_FOCUS"] == role["FORM_FOCUS"] == "0"
    for k in ("REGISTER_WINDOW", "WRITE_SATURATION_GATE", "LLM_PLANNING"):
        assert broad.get(k) == role.get(k) == config.get(k)


def test_agentic_lever_selects_config_then_role(monkeypatch):
    """Agentic lever: on a sustained stall the agent picks a lever from affordances it
    has seen — CONFIG (a committed mode-selector form) first, else ROLE (a vault role !=
    current). No per-AUT flag pre-decides; parabank affords config, agilefant role."""
    import main as _m
    monkeypatch.setenv("AGENTIC_LEVERS", "1")
    monkeypatch.setenv("AGENTIC_LEVER_MIN_STALL", "6")
    monkeypatch.setenv("AGENTIC_LEVER_MIN_ELAPSED", "0")
    monkeypatch.setenv("AGENTIC_LEVER_COOLDOWN", "5")
    admin = "http://x/parabank/admin.htm"
    def _ctx(config_forms, roles, role="account"):
        return SimpleNamespace(
            _current_step=200, _coverage_stall_count=8,
            _config_capable_forms=set(config_forms), _config_swept_forms=set(),
            _config_sweep_count={},
            _agentic_lever_uses=0, _agentic_last_lever_step=-999,
            _diversity_active="", _diversity_exempt=set(), _filled_states=set(),
            _role_cycle_switches=0, _current_role=role, _role_cycle_roles=roles,
            vault=SimpleNamespace(list_roles=lambda a: roles),
            aut_name="parabank", aut_url="http://x/parabank",
            runtime=SimpleNamespace(browser=SimpleNamespace(
                execute=lambda cmd: SimpleNamespace(success=True))))
    # config affordance present → CONFIG lever fires, form marked swept + diversity-active
    ctx = _ctx([admin], ["account", "admin"])
    assert _m._maybe_agentic_lever(ctx, None, elapsed_seconds=300) is True
    assert ctx._config_sweep_count.get(admin) == 1
    assert ctx._agentic_lever_uses == 1
    # stall too low → nothing
    ctx2 = _ctx([admin], [])
    ctx2._coverage_stall_count = 2
    assert _m._maybe_agentic_lever(ctx2, None, elapsed_seconds=300) is False
    # kill switch
    monkeypatch.setenv("AGENTIC_LEVERS", "0")
    assert _m._maybe_agentic_lever(_ctx([admin], ["admin"]), None, elapsed_seconds=300) is False


def test_config_capable_form_recorded_on_symbolic_enum(monkeypatch):
    """A committed form with a SYMBOLIC enum value (jms/ws) is recorded config-capable;
    a numeric-only enum (account id) is not — the mode/data discriminator, no markers."""
    from strategies.form_ops import _detect_config_mode_switch
    monkeypatch.setenv("CONFIG_SWITCH_RESATURATION", "0")   # recording is independent of the reaction
    admin = "http://x/parabank/admin.htm"
    ctx = SimpleNamespace(_pending_enum_payload={admin: {"#loanProcessor": "jms"}},
                          _committed_enum_payload={}, _committed_write_urls={},
                          _config_capable_forms=set())
    _detect_config_mode_switch(ctx, admin)
    assert admin in ctx._config_capable_forms                # symbolic → recorded
    transfer = "http://x/parabank/transfer.htm"
    ctx2 = SimpleNamespace(_pending_enum_payload={transfer: {"#fromAccountId": "13344"}},
                           _committed_enum_payload={}, _committed_write_urls={},
                           _config_capable_forms=set())
    _detect_config_mode_switch(ctx2, transfer)
    assert transfer not in ctx2._config_capable_forms        # numeric id → data, not config


def test_config_mode_externalized_like_role(monkeypatch):
    """Config mode is externalized parallel to _current_role: committing a symbolic-enum
    form records _current_config_mode (active mode) and _config_modes_seen (modes tried),
    and a change logs a transition. Numeric (data) enums are excluded."""
    from strategies.form_ops import _detect_config_mode_switch
    monkeypatch.setenv("CONFIG_SWITCH_RESATURATION", "0")
    admin = "http://x/parabank/admin.htm"
    ctx = SimpleNamespace(_pending_enum_payload={admin: {"#loanProcessor": "jms"}},
                          _committed_enum_payload={}, _committed_write_urls={},
                          _config_capable_forms=set(),
                          _current_config_mode={}, _config_modes_seen={})
    _detect_config_mode_switch(ctx, admin)
    assert ctx._current_config_mode == {"#loanProcessor": "jms"}
    assert ctx._config_modes_seen["#loanProcessor"] == {"jms"}
    # switch to ws → current updates, seen grows
    ctx._pending_enum_payload = {admin: {"#loanProcessor": "ws"}}
    _detect_config_mode_switch(ctx, admin)
    assert ctx._current_config_mode["#loanProcessor"] == "ws"
    assert ctx._config_modes_seen["#loanProcessor"] == {"jms", "ws"}
    # numeric enum (account id) is NOT a mode
    ctx2 = SimpleNamespace(_pending_enum_payload={"http://x/t": {"#fromAccountId": "13344"}},
                           _committed_enum_payload={}, _committed_write_urls={},
                           _config_capable_forms=set(), _current_config_mode={}, _config_modes_seen={})
    _detect_config_mode_switch(ctx2, "http://x/t")
    assert ctx2._current_config_mode == {}


def test_agentic_config_lever_cycles_modes(monkeypatch):
    """The agentic config lever re-sweeps a form up to AGENTIC_CONFIG_SWEEPS_PER_FORM
    times (cycling modes systematically), not once."""
    import main as _m
    monkeypatch.setenv("AGENTIC_LEVERS", "1")
    monkeypatch.setenv("AGENTIC_LEVER_MIN_STALL", "6")
    monkeypatch.setenv("AGENTIC_LEVER_MIN_ELAPSED", "0")
    monkeypatch.setenv("AGENTIC_LEVER_COOLDOWN", "0")
    monkeypatch.setenv("AGENTIC_CONFIG_SWEEPS_PER_FORM", "3")
    admin = "http://x/parabank/admin.htm"
    ctx = SimpleNamespace(
        _current_step=200, _coverage_stall_count=8,
        _config_capable_forms={admin}, _config_swept_forms=set(), _config_sweep_count={},
        _agentic_lever_uses=0, _agentic_last_lever_step=-999,
        _diversity_active="", _diversity_exempt=set(), _filled_states=set(),
        _config_modes_seen={}, _role_cycle_switches=0, _current_role="account",
        _role_cycle_roles=[], vault=None, aut_name="parabank", aut_url="http://x/parabank",
        runtime=SimpleNamespace(browser=SimpleNamespace(execute=lambda cmd: SimpleNamespace(success=True))))
    fired = 0
    for _ in range(5):
        ctx._current_step += 1
        if _m._maybe_agentic_lever(ctx, None, elapsed_seconds=300):
            fired += 1
    assert fired == 3                                  # capped at 3 sweeps of the same form
    assert ctx._config_sweep_count[admin] == 3


def test_inline_probe_consults_memory_and_falls_back_on_failure():
    from strategies.form_ops import _execute_widget_plan
    memory = ComponentInteractionMemory()
    signature = _sig()
    memory.remember_success(signature, "step_plan", steps=DYNTABLE_PLAN)
    calls = []
    generic = [{"op": "click_anchor"}, {"op": "blur"}]
    def execute(sel, value, plan):
        calls.append(plan)
        return SimpleNamespace(success=True, extra={"step_errors": ["rejected"] if len(calls)==1 else []})
    driver = SimpleNamespace(execute_interaction_steps=execute)
    result, used = _execute_widget_plan(driver, memory, signature, "#current", "new", generic)
    assert calls == [DYNTABLE_PLAN, generic]
    assert used == generic and result.success
    assert memory._entries[signature.key].recipe.failure_count == 1


def test_step_plan_substitutes_value_in_selector():
    """Learned named-option selectors must bind the current task value."""
    from types import SimpleNamespace
    page = _FakePage()
    page.evaluate = lambda *a: []
    page.click = lambda sel, **kw: page.ops.append(("click", sel))
    driver = object.__new__(PlaywrightDriver)
    driver._handles = SimpleNamespace(page=page)
    driver._wait_networkidle = lambda **kw: None
    driver.drain_captured_requests = lambda: []
    result = driver.execute_interaction_steps("#trigger", "Review", [
        {"op": "click_anchor"},
        {"op": "click", "sel": '[role="dialog"] > [name="{value}"]'},
    ])
    assert result.success and not result.extra["step_errors"]
    assert page.ops == [("click", "#trigger"),
                        ("click", '[role="dialog"] > [name="Review"]')]
