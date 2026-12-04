"""Task-conditioned dropdown strategy using the existing planning interface.

Submit semantic goals, not selector/action scripts. Navigation supplies the task's
starting location; all interaction targets are discovered from the live DOM.
"""

from __future__ import annotations
import json
import os
import time
import uuid
from core.component_memory import build_component_signature
from agent_framework import ActionCommand, PlanningNode, PlanningStatus
from core.structured_observer import capture_structured_observer_snapshot
from core.dropdown_objects import observe_dropdowns, PROBE

PREFIX = "dropdown-task:"


def submit_dropdown_goal(runtime, *, goal, start_url, component_label, option):
    node = PlanningNode(
        goal=goal,
        motivation=PREFIX
        + json.dumps(
            dict(start_url=start_url, component_label=component_label, option=option)
        ),
        post_conditions=["DROPDOWN_OPTION_SELECTED"],
    )
    runtime.planning_tree.add_node(node)
    runtime.orchestrator.plan(goal)
    return node


def task_nodes(runtime):
    return [
        n for n in runtime.planning_tree.iter_nodes() if n.motivation.startswith(PREFIX)
    ]


def execute_pending_dropdown_goal(ctx):
    runtime = ctx.runtime
    nodes = [n for n in task_nodes(runtime) if n.status == PlanningStatus.PENDING]
    if not nodes:
        return None
    node = nodes[0]
    spec = json.loads(node.motivation[len(PREFIX) :])
    driver = runtime.browser
    runtime.orchestrator.plan(node.goal)
    runtime.planning_tree.update_node_status(node.goal, PlanningStatus.ACTIVE)
    completed = False
    error = None
    navigation_seconds = 0.0
    operation_started = None
    provenance = dict(mechanism="exploration", memory_attempted=False, memory_success=False,
                      memory_fallback=False, learned=False, learning_seconds=0.0)
    try:
        nav_started = time.perf_counter()
        nav = driver.execute(
            ActionCommand(node.goal, "navigate", {"url": spec["start_url"]})
        )
        if not nav.success:
            raise ValueError("Task starting location unavailable")
        navigation_seconds = time.perf_counter() - nav_started
        operation_started = time.perf_counter()
        snapshot = capture_structured_observer_snapshot(driver.page)
        candidates = [
            c
            for c in observe_dropdowns(driver.page)
            if c["label"] == spec["component_label"]
        ]
        if len(candidates) != 1:
            raise ValueError("Missing or ambiguous observed dropdown")
        component = candidates[0]
        value = spec["option"]

        memory = getattr(getattr(ctx, "_loop_ctx", None), "component_memory", None)
        if os.environ.get("COMPONENT_MEMORY_ENABLED", "1") != "1":
            memory = None
        signature = build_component_signature(
            field_type="dropdown", semantic_role="UNKNOWN", label_text=component["label"])
        learned_steps = []

        def selected():
            state = driver.page.locator(component["selector"]).evaluate(PROBE, value)
            return bool(state["selected_matches"] and not state["open"] and not state["errors"])

        def explore():
            # This callback runs only after PO lookup/replay has declined or failed.
            suggestion = memory.suggest(signature) if memory is not None else None
            if suggestion and suggestion.steps:
                provenance["memory_attempted"] = True
                try:
                    result = driver.execute_interaction_steps(
                        component["trigger_selector"], value, suggestion.steps)
                    extra = getattr(result, "extra", {}) or {}
                    provenance["memory_evidence"] = dict(
                        step_errors=extra.get("step_errors", []),
                        api_evidence=[dict(method=getattr(r, "method", ""),
                                           status=getattr(r, "status", 0),
                                           failed=getattr(r, "failed", False))
                                      for r in extra.get("api_requests", [])])
                    success = bool(result.success and not extra.get("step_errors")
                                   and not extra.get("has_api_failure") and selected())
                except Exception:
                    success = False
                provenance["memory_success"] = success
                if success:
                    provenance["mechanism"] = "component_memory"
                    memory.remember_success(signature, "step_plan", steps=suggestion.steps)
                    return
                memory.remember_failure(signature, "step_plan")
                provenance["memory_fallback"] = True

            # Fallback resumes from the observed partial state, without synthetic
            # close/reset operations. Every action is dispatched and reobserved.
            before = driver.page.locator(component["selector"]).evaluate(PROBE, value)
            if not before["open"] and not before["selected_matches"]:
                result = driver.execute(
                    ActionCommand(
                        node.goal, "click", {"selector": component["trigger_selector"]}
                    )
                )
                if not result.success:
                    return
                learned_steps.append({"op": "click_anchor"})
            state = driver.page.locator(component["selector"]).evaluate(PROBE, value)
            if state["open"]:
                from core.dropdown_objects import DropdownRuntime

                binder = getattr(
                    getattr(driver, "page_objects", None), "dropdown", None
                )
                if binder is None:
                    binder = DropdownRuntime(
                        type("BindingContext", (), {"driver": driver})()
                    )
                target = binder.bind(component, "option", value)
                # Use the actual named child in the observed owner's portal.
                portal = (
                    driver.page.locator(component["selector"])
                    .locator("[aria-controls]")
                    .get_attribute("aria-controls")
                )
                token = uuid.uuid4().hex
                target.evaluate('(e,t)=>e.setAttribute("data-po-explore-binding",t)', token)
                selector = '[data-po-explore-binding="'+token+'"]'
                # Learn from this live portal, rather than storing its transient ID.
                reusable_selector = None
                if memory is not None:
                    menu = driver.page.locator("[id=" + json.dumps(portal) + "]")
                    role = menu.get_attribute("role")
                    reusable_selector = (menu.evaluate("e=>e.tagName.toLowerCase()")
                                         + "[role=" + json.dumps(role) + "] > [name="
                                         + json.dumps("{value}") + "]")
                    if driver.page.locator(reusable_selector.replace("{value}", value)).count() != 1:
                        reusable_selector = None
                try:
                    result = driver.execute(ActionCommand(node.goal, "click", {"selector": selector}))
                finally:
                    driver.page.locator(selector).evaluate_all(
                        '(es)=>es.forEach(e=>e.removeAttribute("data-po-explore-binding"))')
                if result.success and reusable_selector:
                    learned_steps.append({"op": "click", "sel": reusable_selector})
            if memory is not None and selected() and len(learned_steps) == 2:
                tick = time.perf_counter()
                memory.remember_success(signature, "step_plan", source="exploration", steps=learned_steps)
                provenance["learning_seconds"] += time.perf_counter() - tick
                provenance["learned"] = True

        po = getattr(driver, "page_objects", None)
        if po:
            completed = po.dropdown.select_option(component, value, node.goal, explore)
            # Existing step plans execute through their own executor, outside the
            # PO action recorder. Validate their result using their evidence and
            # the shared live postcondition, without treating it as PO success.
            if (provenance["memory_success"] and selected()
                    and po.dropdown.last_outcome.get('persistence') not in {'failed', 'uncertain'}):
                completed = True
        else:
            explore()
            state = driver.page.locator(component["selector"]).evaluate(PROBE, value)
            completed = bool(
                state["selected_matches"] and not state["open"] and not state["errors"]
            )
        if po and po.dropdown.last_outcome.get("replayed"):
            provenance["mechanism"] = "generated_po"
        ctx._dropdown_last_result = dict(
            navigation_seconds=navigation_seconds,
            operation_seconds=time.perf_counter() - operation_started,
            provenance=provenance,
            goal=node.goal,
            completed=completed,
            component=component,
            observer_element_count=snapshot["element_count"],
            po_outcome=po.dropdown.last_outcome if po else None,
        )
    except Exception as exc:
        error = type(exc).__name__ + ": " + str(exc)
        ctx._dropdown_last_result = dict(goal=node.goal, completed=False, error=error,
            navigation_seconds=navigation_seconds, provenance=provenance,
            operation_seconds=time.perf_counter()-operation_started if operation_started else 0.0)
    runtime.planning_tree.update_node_status(
        node.goal, PlanningStatus.SUCCESS if completed else PlanningStatus.FAILED
    )
    runtime.orchestrator.notify_node_status_changed(node)
    return completed
