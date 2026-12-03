"""Task-conditioned dropdown strategy using the existing planning interface.

Submit semantic goals, not selector/action scripts. Navigation supplies the task's
starting location; all interaction targets are discovered from the live DOM.
"""

from __future__ import annotations
import json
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
    try:
        nav = driver.execute(
            ActionCommand(node.goal, "navigate", {"url": spec["start_url"]})
        )
        if not nav.success:
            raise ValueError("Task starting location unavailable")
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

        def explore():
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
                selector = (
                    "[id="
                    + json.dumps(portal)
                    + "] > [name="
                    + json.dumps(target.get_attribute("name"))
                    + "]"
                )
                driver.execute(
                    ActionCommand(node.goal, "click", {"selector": selector})
                )

        po = getattr(driver, "page_objects", None)
        if po:
            completed = po.dropdown.select_option(component, value, node.goal, explore)
        else:
            explore()
            state = driver.page.locator(component["selector"]).evaluate(PROBE, value)
            completed = bool(
                state["selected_matches"] and not state["open"] and not state["errors"]
            )
        ctx._dropdown_last_result = dict(
            goal=node.goal,
            completed=completed,
            component=component,
            observer_element_count=snapshot["element_count"],
            po_outcome=po.dropdown.last_outcome if po else None,
        )
    except Exception as exc:
        error = type(exc).__name__ + ": " + str(exc)
        ctx._dropdown_last_result = dict(goal=node.goal, completed=False, error=error)
    runtime.planning_tree.update_node_status(
        node.goal, PlanningStatus.SUCCESS if completed else PlanningStatus.FAILED
    )
    runtime.orchestrator.notify_node_status_changed(node)
    return completed
