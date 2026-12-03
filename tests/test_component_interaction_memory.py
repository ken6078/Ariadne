import os
import sys
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.agent_logic import AgentLoopContext  # noqa: E402
from strategies.form_ops import _fill_form_fields  # noqa: E402
from agent_framework.resource_injector import GenericResourceInjector, SyntheticDataGenerator  # noqa: E402


class EmptyProvider:
    def get(self, resource_type: str):
        return None


class StubPage:
    def __init__(self):
        self.fill_calls = []
        self.press_calls = []
        self.evaluate_calls = []

    def fill(self, selector, value):
        self.fill_calls.append((selector, value))

    def press(self, selector, key):
        self.press_calls.append((selector, key))

    def evaluate(self, script, arg):
        self.evaluate_calls.append((script, arg))
        return None


class StubBrowser:
    def __init__(self):
        self.page = StubPage()
        self.commands = []

    def execute(self, command):
        self.commands.append(command)
        return SimpleNamespace(extra={"api_requests": [], "has_api_failure": False})

    def observe_state(self):
        return {"url": "http://localhost/form", "title": "Tag Form", "html": "<form></form>"}

    def drain_captured_requests(self):
        return []

    def _wait_networkidle(self, timeout_ms=3000):
        return None


def _make_ctx(perception, llm_service, loop_ctx=None):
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
        _loop_ctx=loop_ctx or AgentLoopContext(),
    )


def test_component_recipe_learned_once_then_reused():
    field = SimpleNamespace(
        selector="#tags",
        field_type="text",
        semantic_role="UNKNOWN",
        name="tags",
        placeholder="Type a tag and press Enter",
        label="Tags",
        code_editor="",
    )
    perception = SimpleNamespace(
        form_fields=[field],
        has_login_form=False,
        error_signals=[],
    )

    loop_ctx = AgentLoopContext()
    llm_calls = {"recipes": 0}

    def _generate_form_values(fields, **kwargs):
        return {"#tags": "qa-tag"}

    def _infer_interaction_recipes(fields, **kwargs):
        llm_calls["recipes"] += 1
        return {"#tags": "TYPE_ENTER"}

    loop_ctx.llm_service = SimpleNamespace(
        fill_enabled=True,
        classify_enabled=False,
        generate_form_values=_generate_form_values,
        infer_interaction_recipes=_infer_interaction_recipes,
    )
    ctx = _make_ctx(perception, loop_ctx.llm_service, loop_ctx=loop_ctx)
    injector = GenericResourceInjector(provider=EmptyProvider(), generator=SyntheticDataGenerator())

    with patch("strategies.form_ops._budget_check", lambda *args, **kwargs: None), \
         patch("strategies.form_ops._budget_pause", lambda *args, **kwargs: None), \
         patch("strategies.form_ops._budget_resume", lambda *args, **kwargs: None):
        payload_first = _fill_form_fields(ctx, ctx.runtime.browser.observe_state(), injector)

    assert payload_first == {"#tags": "qa-tag"}
    assert llm_calls["recipes"] == 1
    assert ctx.runtime.browser.page.press_calls == [("#tags", "Enter")]

    first_memory = loop_ctx.component_memory.suggest(
        loop_ctx.component_memory._entries[next(iter(loop_ctx.component_memory._entries))].signature
    )
    assert first_memory is not None
    assert first_memory.recipe_type == "type_enter"

    ctx.runtime.browser.page.press_calls.clear()

    def _infer_should_not_run(fields, **kwargs):
        raise AssertionError("LLM recipe inference should not run after memory is learned")

    loop_ctx.llm_service = SimpleNamespace(
        fill_enabled=True,
        classify_enabled=False,
        generate_form_values=_generate_form_values,
        infer_interaction_recipes=_infer_should_not_run,
    )

    with patch("strategies.form_ops._budget_check", lambda *args, **kwargs: None), \
         patch("strategies.form_ops._budget_pause", lambda *args, **kwargs: None), \
         patch("strategies.form_ops._budget_resume", lambda *args, **kwargs: None):
        payload_second = _fill_form_fields(ctx, ctx.runtime.browser.observe_state(), injector)

    assert payload_second == {"#tags": "qa-tag"}
    assert ctx.runtime.browser.page.press_calls == [("#tags", "Enter")]


@pytest.mark.parametrize("step_failed", [False, True])
def test_form_preserves_and_dispatches_learned_steps(step_failed):
    from core.component_memory import build_component_signature
    field = SimpleNamespace(selector="#widget", field_type="text", semantic_role="UNKNOWN",
                            name="widget", placeholder="", label="Widget", code_editor="")
    perception = SimpleNamespace(form_fields=[field], has_login_form=False, error_signals=[])
    loop = AgentLoopContext()
    sig = build_component_signature(field_type="text", semantic_role="UNKNOWN", name_attr="widget",
                                    label_text="Widget", selector="#widget")
    steps = [{"op": "click_anchor"}, {"op": "type", "val": "{value}"}, {"op": "press", "val": "Enter"}]
    loop.component_memory.remember_success(sig, "step_plan", steps=steps)
    ctx = _make_ctx(perception, None, loop)
    calls = []
    ctx.runtime.browser.execute_interaction_steps = lambda sel, value, plan: (
        calls.append((sel, value, plan)) or SimpleNamespace(success=True, extra={"api_requests": [], "step_errors": ["failed"] if step_failed else []}))
    injector = GenericResourceInjector(provider=EmptyProvider(), generator=SyntheticDataGenerator())
    with patch("strategies.form_ops._budget_check", lambda *a, **k: None):
        _fill_form_fields(ctx, ctx.runtime.browser.observe_state(), injector)
    assert len(calls) == 1 and calls[0][0] == "#widget" and calls[0][2] == steps
    assert any(c.action_name == "fill_many" for c in ctx.runtime.browser.commands) == step_failed
    assert loop.component_memory.suggest(sig).steps == steps
    entry = loop.component_memory._entries[sig.key].recipe
    assert entry.failure_count == int(step_failed)
    assert entry.success_count == (1 if step_failed else 2)
