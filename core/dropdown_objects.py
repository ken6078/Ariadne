"""Evidence-backed custom Dropdowns with controlled portal association.

No application classes, routes, IDs, option values or workflows are encoded here.
The supplemental probe observes titled SVG triggers and ARIA-linked portals.
"""

from __future__ import annotations
import hashlib
import json
import uuid
from agent_framework import ActionCommand
from core.po_context import (compare_features, context_key, classify_failure,
                             Failure, SemanticMismatch, persistence_outcome, NetworkEvidence)

# Full DOM paths avoid the original observer's five-ancestor truncation. These
# locators are observation results, never generated PO constants.
OBSERVE = r"""() => {
 const visible=e=>!!e && e.checkVisibility() && !!(e.offsetWidth||e.offsetHeight);
 const path=e=>{let p=[];while(e && e!==document.body){const t=e.tagName.toLowerCase();
 p.unshift(t+':nth-of-type('+([...e.parentElement.children].filter(x=>x.tagName===e.tagName).indexOf(e)+1)+')');e=e.parentElement;}return 'body > '+p.join(' > ');};
 return [...document.querySelectorAll('svg > title')].flatMap(t=>{
 const trigger=t.parentElement.parentElement,root=trigger.parentElement;
 if(!visible(trigger)||!root||!trigger.querySelector('[title]')||trigger.querySelector('input,textarea'))return [];
 const label=t.textContent.trim(); if(!label)return [];
 return [{selector:path(root),trigger_selector:path(trigger),label,
 selected:trigger.querySelector('[title]').getAttribute('title'),
 features:{root_tag:root.tagName.toLowerCase(),trigger_tag:trigger.tagName.toLowerCase(),
 semantic_label:label,shape:[...trigger.querySelectorAll('*')].map(e=>e.tagName.toLowerCase()+':'+(e.getAttribute('role')||''))}}];
 });
}"""

PROBE = r"""(root,value)=>{
 const visible=e=>!!e && e.checkVisibility() && !!(e.offsetWidth||e.offsetHeight);
 const control=root.querySelector('[aria-expanded="true"][aria-controls]');
 const menu=control && document.getElementById(control.getAttribute('aria-controls'));
 const options=menu?[...menu.children].filter(e=>e.hasAttribute('name')||e.getAttribute('role')==='option'):[];
 const trigger=[...root.children].find(e=>e.querySelector('svg > title'));
 const selected=trigger && trigger.querySelector('[title]');
 return {visible:visible(root),open:!!(menu&&visible(menu)),
 selected_matches:!!selected&&selected.getAttribute('title')===value,
 errors:[...root.querySelectorAll('[role="alert"],[aria-invalid="true"]'),...(menu?menu.querySelectorAll('[role="alert"],[aria-invalid="true"]'):[])].some(visible),
 component_id:(root.__poDropdownId ||= 'dropdown-'+(window.__poDropdownSeq=(window.__poDropdownSeq||0)+1)),
 menu_structure:menu?{tag:menu.tagName.toLowerCase(),role:menu.getAttribute('role')||'',
 option_shapes:[...new Set(options.map(e=>e.tagName.toLowerCase()+':'+(e.getAttribute('role')||'')+':name'))].sort()}:null,
 option_matches:options.filter(e=>visible(e)&&(e.getAttribute('name')||e.getAttribute('aria-label')||e.textContent.trim())===value&&e.textContent.trim()===value).length};
}"""


def observe_dropdowns(page):
    return page.evaluate(OBSERVE)


class DropdownAnalyzer:
    @staticmethod
    def qualifies(trace):
        actions = trace.get("actions", [])
        if len(actions) != 2:
            return False
        a, b = actions
        for i, x in enumerate(actions):
            if (
                x.get("action") != "click"
                or not x.get("validated")
                or not x.get("execution_success")
                or x.get("sensitive")
                or any(
                    e.get("failed") or e.get("status", 0) >= 400
                    for e in x.get("api_evidence", [])
                )
                or x.get("sequence") != a.get("sequence", 0) + i
                or not a.get("component_id")
                or x.get("component_id") != a["component_id"]
                or x.get("task_id") != a.get("task_id")
                or x.get("page_before") != a.get("page_before")
                or x.get("page_after") != a.get("page_before")
                or x.get("before", {}).get("errors") is not False
                or x.get("after", {}).get("errors") is not False
            ):
                return False
        return bool(
            a.get("binding") == {"kind": "anchor"}
            and b.get("binding") == {"kind": "option"}
            and a.get("parameters") == {}
            and b.get("parameters") == {"option": "{{option}}"}
            and a["before"].get("open") is False
            and not a["before"].get("selected_matches")
            and a["after"] == b["before"]
            and a["after"].get("open") is True
            and a["after"].get("option_matches") == 1
            and (a["after"].get("menu_structure") or {}).get("role")
            in ("dialog", "listbox", "menu")
            and b["after"].get("open") is False
            and b["after"].get("selected_matches") is True
            and a["before"].get("visible")
            and b["after"].get("visible")
        )


class DropdownGenerator:
    @staticmethod
    def generate(trace):
        if not DropdownAnalyzer.qualifies(trace):
            return None
        from core.page_objects import validate_po

        a, b = trace["actions"]
        features = dict(trace["features"], menu_structure=a["after"]["menu_structure"])
        steps = [
            dict(
                action=x["action"],
                target=x["binding"]["kind"],
                **({"option": x["parameters"]["option"]} if x["parameters"] else {}),
            )
            for x in (a, b)
        ]
        identity = json.dumps(dict(features=features, steps=steps), sort_keys=True)
        po = dict(
            id=hashlib.sha256(identity.encode()).hexdigest()[:16],
            name="Dropdown",
            component_type="dropdown",
            tags=["dropdown", "select-option", features["semantic_label"]],
            description="Select a named option in an observed ARIA-linked custom dropdown.",
            features=features,
            parameters=["option"],
            locators={
                "anchor": ":scope > observed-trigger",
                "option": "aria-controls > named-child({{option}})",
            },
            steps=steps,
            preconditions=[
                "component-compatible",
                "anchor-visible",
                "dropdown-closed",
                "option-differs",
                "no-visible-errors",
            ],
            postconditions=[
                "selected-option-matches",
                "dropdown-closed",
                "same-page",
                "no-visible-errors",
            ],
            source_trace_id=trace["id"],
            confidence=0.95,
        )
        validate_po(po)
        return po


class DropdownRuntime:
    def __init__(self, runtime):
        self.runtime = runtime
        self.context = None
        self.last_outcome = None

    def probe(self, component, value):
        loc = self.runtime.driver.page.locator(component["selector"])
        return loc.evaluate(PROBE, value) if loc.count() == 1 else None

    def bind(self, component, kind, value):
        page = self.runtime.driver.page
        root = page.locator(component["selector"])
        if kind == "anchor":
            target = page.locator(component["trigger_selector"])
        else:
            control = root.locator('[aria-expanded="true"][aria-controls]')
            if control.count() != 1:
                raise ValueError("Missing unique portal owner")
            portal_id = control.get_attribute("aria-controls")
            portal = page.locator("[id=" + json.dumps(portal_id) + "]")
            # The relation, name and exact text were observed, not inferred from CSS.
            target = portal.locator(":scope > [name=" + json.dumps(value) + "]").filter(
                has_text=value
            )
            if target.count() == 0:
                target = portal.get_by_role('option', name=value, exact=True)
                if self.context is not None:
                    self.context['rebindings'].append('option-role-and-accessible-name')
            if target.count() == 1 and target.inner_text().strip() != value:
                raise ValueError("Option text mismatch")
        if target.count() != 1:
            raise ValueError("Ambiguous dropdown target")
        return target

    def execute(self, command, execute):
        ctx = self.context
        rt = self.runtime
        before = self.probe(ctx["component"], ctx["value"])
        page_before = rt.page_id()
        selector = str(command.params.get("selector", ""))
        kind = None
        for candidate in ("anchor", "option"):
            try:
                handle = self.bind(
                    ctx["component"], candidate, ctx["value"]
                ).element_handle()
                if rt.driver.page.locator(selector).evaluate("(e,t)=>e===t", handle):
                    kind = candidate
                    break
            except Exception:
                pass
        result = execute(command)
        after = self.probe(ctx["component"], ctx["value"])
        extra = getattr(result, "extra", {}) or {}
        requests = extra.get("api_requests", [])
        api_ok = not extra.get("has_api_failure") and not any(
            getattr(r, "failed", False) or getattr(r, "status", 0) >= 400
            for r in requests
        )
        valid = bool(
            before
            and after
            and kind
            and command.action_name == "click"
            and command.goal_id == ctx["task"]
            and result.success
            and api_ok
            and rt.page_id() == page_before
            and before["component_id"] == after["component_id"]
            and before["visible"]
            and after["visible"]
            and not before["errors"]
            and not after["errors"]
        )
        if kind == "anchor":
            valid = bool(
                valid
                and not before["open"]
                and after["open"]
                and after["option_matches"] == 1
            )
        elif kind == "option":
            valid = bool(
                valid
                and before["open"]
                and not after["open"]
                and after["selected_matches"]
            )
        else:
            valid = False
        record = rt.recorder.action(
            action=command.action_name,
            task_id=ctx["task"],
            selector=selector.replace(ctx["value"], "{{option}}"),
            before=before,
            after=after,
            page_before=page_before,
            page_after=rt.page_id(),
            success=result.success,
            validated=valid,
            parameterized=False,
            sensitive=False,
            resource_refs=[],
            binding={"kind": kind or "unsupported"},
            component_id=hashlib.sha256(
                (page_before + str((before or {}).get("component_id", ""))).encode()
            ).hexdigest()[:16],
            parameters={"option": "{{option}}"} if kind == "option" else {},
            application_failure=not api_ok,
            api_evidence=[
                {
                    "method": getattr(r, "method", ""),
                    "status": getattr(r, "status", 0),
                    "failed": getattr(r, "failed", False),
                }
                for r in requests
            ],
        )
        ctx["actions"].append(record)
        return result

    def operation(self, component, value, task, callback, replay=False):
        rt = self.runtime
        rt._pending = None
        self.context = dict(component=component, value=value, task=task, actions=[], rebindings=[])
        trace = dict(
            id=uuid.uuid4().hex,
            component_type="dropdown",
            features=component["features"],
            actions=self.context["actions"],
            replay=replay,
            rebinding_evidence=self.context['rebindings'],
        )
        network = NetworkEvidence(rt.driver.page)
        try:
            with network:
                callback()
        finally:
            trace['network_evidence'] = network.requests
            self.context = None
            rt._pending = None
            trace["accepted"] = DropdownAnalyzer.qualifies(trace)
            self.last_trace = trace
            rt.recorder.save(trace)
        return trace

    def select_option(self, component, value, task, explore):
        rt = self.runtime
        if self.context is not None:
            raise RuntimeError("Nested dropdown operations")
        before = self.probe(component, value)
        eligible = bool(
            before
            and before["visible"]
            and not before["open"]
            and not before["errors"]
            and not before["selected_matches"]
        )
        po = None
        decision = None
        rejections = []
        context = context_key(rt.page_id(), component["selector"], component["features"], value)
        if eligible and rt.config.reuse:
            for candidate in rt.repository.search(component_type="dropdown"):
                closed = {
                    k: v
                    for k, v in candidate["features"].items()
                    if k != "menu_structure"
                }
                match = compare_features(closed, component["features"])
                if not match.allowed:
                    rejections.append(dict(po_id=candidate['id'], source_trace_id=candidate['source_trace_id'],
                                           classification=match.classification.value, evidence=match.evidence))
                elif not rt.repository.available(candidate['id'], context):
                    rejections.append(dict(po_id=candidate['id'], classification='temporarily_failed',
                                           evidence={'binding_excluded': True}))
                if (rt.repository.available(candidate["id"], context)
                        and candidate["confidence"] >= .9 and match.allowed):
                    po, decision = candidate, match
                    break
        attempted = bool(po)
        success = False
        if po:

            def replay():
                for step in po["steps"]:
                    if step["target"] == "option":
                        live = self.probe(component, value)
                        if not live or not live["open"]:
                            raise ValueError("Missing open portal")
                        menu_match = compare_features(po["features"]["menu_structure"], live["menu_structure"] or {})
                        if not menu_match.allowed:
                            raise SemanticMismatch("Portal semantics changed")
                        if menu_match.classification.value == 'adaptable':
                            self.context['rebindings'].append('equivalent-portal-role')
                    target = self.bind(component, step["target"], value)
                    token = uuid.uuid4().hex
                    target.evaluate(
                        '(e,t)=>e.setAttribute("data-po-live-binding",t)', token
                    )
                    bound = '[data-po-live-binding="' + token + '"]'
                    try:
                        result = rt.driver.execute(
                            ActionCommand(task, step["action"], {"selector": bound})
                        )
                        if (
                            not result.success
                            or not self.context["actions"][-1]["validated"]
                        ):
                            break
                    finally:
                        rt.driver.page.locator(bound).evaluate_all(
                            '(es)=>es.forEach(e=>e.removeAttribute("data-po-live-binding"))'
                        )

            error = None
            self.last_trace = None
            try:
                success = self.operation(component, value, task, replay, True)["accepted"]
            except Exception as exc:
                error = exc
                success = False
            trace = self.last_trace or {}
            actions = trace.get("actions", [])
            persistence = persistence_outcome(rt.driver, actions + [{'api_evidence': trace.get('network_evidence', [])}])
            reason = 'postconditions-passed' if success else classify_failure(actions, error).value
            if success and persistence in {'failed', 'uncertain'}:
                success = False
                reason = Failure.APPLICATION.value if persistence == 'failed' else Failure.UNCERTAIN.value
            rebound = sorted(set(trace.get('rebinding_evidence', [])))
            binding_class = 'adaptable' if rebound else decision.classification.value
            self.replay_evidence = dict(classification=(binding_class if success else
                'incompatible' if reason == Failure.SEMANTIC.value else 'temporarily_failed'),
                binding_classification=binding_class, dynamic_rebound=bool(rebound), rebinding_evidence=rebound,
                matching=decision.evidence, trace_id=trace.get('id'),
                exception_type=type(error).__name__ if error else None,
                persistence=persistence, failure=None if success else reason)
            rt.repository.replay_result(po["id"], success, task, reason, context=context,
                                        evidence=self.replay_evidence)
        if po and reason == Failure.UNCERTAIN.value:
            # A mutation may already have happened. Repeating it through fallback
            # cannot resolve uncertainty and may duplicate non-idempotent work.
            self.last_outcome = dict(replayed=False, fallback=False, completed=False, **self.replay_evidence)
            return False
        if success:
            self.last_outcome = dict(replayed=True, fallback=False, completed=True,
                                     **self.replay_evidence)
            return True
        self.last_outcome = dict(replayed=False, fallback=attempted, completed=False,
            classification='temporarily_failed' if not eligible or any(r['classification']=='temporarily_failed' for r in rejections)
                else 'incompatible', matching_rejections=rejections)
        try:
            trace = self.operation(component, value, task, explore)
        except Exception:
            self.last_outcome.update(getattr(self, 'replay_evidence', {}) if attempted else {})
            raise
        if trace["accepted"] and rt.config.generate:
            from core.page_objects import POGenerator
            for definition in POGenerator.generate_many(trace, config=rt.config):
                rt.repository.save(definition)
        after = self.probe(component, value)
        completed = bool(
            after
            and after["selected_matches"]
            and not after["open"]
            and not after["errors"]
            and all(a["validated"] for a in trace["actions"])
            and (bool(trace["actions"]) or not attempted)
        )
        persistence = persistence_outcome(rt.driver, trace["actions"] + [{'api_evidence': trace.get('network_evidence', [])}])
        if persistence in {'failed', 'uncertain'}:
            completed = False
        self.last_outcome = dict(
            replayed=False, fallback=attempted, completed=completed,
            **(self.replay_evidence if attempted else dict(classification=self.last_outcome['classification'],
                matching_rejections=rejections)))
        self.last_outcome["persistence"] = persistence
        if persistence == 'uncertain':
            self.last_outcome["failure"] = Failure.UNCERTAIN.value
        return completed
