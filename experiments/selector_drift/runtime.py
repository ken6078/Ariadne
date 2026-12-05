"""ContextAwarePO-v2: experimental runtime; production imports never select it.

The original action recorder, generator and postcondition/persistence gates are
retained. A cold validated trace supplies the semantic inventory sidecar.
"""
import hashlib
import json
import uuid
from pathlib import Path
from collections import Counter
from agent_framework import ActionCommand
from core.dropdown_objects import DropdownAnalyzer, DropdownGenerator
from core.po_context import (compare_features, context_key, classify_failure, Failure,
    SemanticMismatch, persistence_outcome, NetworkEvidence, Match, Compatibility, normalized_name)


PROBE_V2 = r"""(root,value)=>{
 const visible=e=>!!e && e.checkVisibility() && !!(e.offsetWidth||e.offsetHeight);
 const norm=s=>(s||'').toLowerCase().replace(/[^\p{L}\p{N}_]+/gu,' ').trim();
 const controls=[...root.querySelectorAll('[aria-expanded="true"][aria-controls]')];
 const control=controls[0]||null;
 const id=control?.getAttribute('aria-controls');
 const portals=id?[...document.querySelectorAll('[id]')].filter(e=>e.id===id):[];
 const menu=portals.length===1?portals[0]:null;
 const options=menu?[...menu.querySelectorAll('[name],[role="option"],[role="menuitem"],[role="button"],[role="checkbox"]')].filter(visible):[];
 const trigger=[...root.children].find(e=>e.querySelector('svg > title'));
 const selected=trigger?.querySelector('[title]');
 const label=e=>e.getAttribute('aria-label')||e.textContent.trim();
 const effectiveRole=e=>e.getAttribute('role')||({BUTTON:'button',INPUT:'input',SELECT:'combobox',TEXTAREA:'textbox',A:e.hasAttribute('href')?'link':'option'}[e.tagName]||'option');
 return {visible:visible(root),open:visible(menu),
 selected_matches:!!selected&&norm(selected.getAttribute('title'))===norm(value),
 errors:[...root.querySelectorAll('[role="alert"],[aria-invalid="true"]'),...(menu?menu.querySelectorAll('[role="alert"],[aria-invalid="true"]'):[])].some(visible),
 component_id:(root.__poDropdownId ||= 'dropdown-'+(window.__poDropdownSeq=(window.__poDropdownSeq||0)+1)),
 menu_structure:menu?{tag:menu.tagName.toLowerCase(),role:menu.getAttribute('role')||'',
 option_shapes:[...new Set(options.map(e=>e.tagName.toLowerCase()+':'+(e.getAttribute('role')||'')+':name'))].sort()}:null,
 option_matches:options.filter(e=>norm(label(e))===norm(value)).length,
 semantic_contract:menu?{portal_id:id,owner_count:portals.length===1?[...document.querySelectorAll('[aria-controls]')].filter(e=>e.getAttribute('aria-controls')===id).length:0,
 root_role:root.getAttribute('role')||'',owner_tag:control.tagName.toLowerCase(),owner_role:control.getAttribute('role')||'',
 portal_role:menu.getAttribute('role')||'',
 options:options.map(e=>({name:label(e),role:effectiveRole(e),name_consistent:!e.hasAttribute('aria-labelledby')&&norm(label(e))===norm(e.textContent),disabled:e.getAttribute('aria-disabled')==='true'||e.hasAttribute('disabled'),
 nested:!!e.querySelector('button,input,select,textarea,a[href],[role="button"],[role="checkbox"],[role="option"]')}))}:null};
}"""

class ContextAwarePOv2:
    def __init__(self, runtime):
        self.runtime = runtime
        self.context = None
        self.last_outcome = None
        path = Path(runtime.config.directory) / 'v2-semantic-contracts.json' if hasattr(runtime, 'config') else None
        self.contracts = json.loads(path.read_text()) if path and path.exists() else {}

    def probe(self, component, value):
        loc = self.runtime.driver.page.locator(component["selector"])
        return loc.evaluate(PROBE_V2, value) if loc.count() == 1 else None

    def bind(self, component, kind, value):
        page = self.runtime.driver.page
        root = page.locator(component['selector'])
        if root.count() != 1:
            raise ValueError('Missing unique component root')
        target = page.locator(component['trigger_selector'])
        if target.count() != 1 or not target.evaluate('(e,r)=>r.contains(e)', root.element_handle()):
            raise ValueError('Trigger outside unique component root')
        if kind == 'anchor':
            return target
        probe = self.probe(component, value)
        contract = (probe or {}).get('semantic_contract') or {}
        if contract.get('owner_count') != 1 or not probe['open']:
            raise ValueError('Missing unique portal owner')
        portal_id = contract['portal_id']
        if self.context is not None:
            previous = self.context.setdefault('portal_id', portal_id)
            if previous != portal_id:
                raise SemanticMismatch('Portal ownership changed during operation')
        portal = page.locator('[id=' + json.dumps(portal_id) + ']')
        # Enumeration remains inside the unique aria-controls portal. No page text search.
        candidates = portal.locator('[name], [role="option"], [role="menuitem"], [role="button"], [role="checkbox"]')
        targets = []
        for i in range(candidates.count()):
            option = candidates.nth(i)
            label = option.get_attribute('aria-label') or option.inner_text()
            if normalized_name(label) == normalized_name(value) and option.is_visible():
                targets.append(option)
        if len(targets) != 1:
            raise ValueError('Missing or ambiguous target option')
        target = targets[0]
        role = target.get_attribute('role') or 'option'
        if role != 'option' or target.get_attribute('aria-disabled') == 'true':
            raise SemanticMismatch('Incompatible option interaction role')
        if self.context is not None and (target.get_attribute('name') != value or not target.evaluate('(e,p)=>e.parentElement===p', portal.element_handle())):
            self.context['rebindings'].append('unique-owner-scoped-semantic-option')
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
        self.context = dict(component=component, value=value, task=task, actions=[], rebindings=[], semantic_decisions=[])
        trace = dict(
            id=uuid.uuid4().hex,
            component_type="dropdown",
            features=component["features"],
            actions=self.context["actions"],
            replay=replay,
            rebinding_evidence=self.context['rebindings'],
            semantic_evidence=self.context['semantic_decisions'],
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
            if trace['accepted'] and not replay:
                contract = trace['actions'][0]['after'].get('semantic_contract')
                if contract:
                    self.contracts[trace['id']] = {k:v for k,v in contract.items() if k != 'portal_id'}
                    path = rt.recorder.directory if hasattr(rt.recorder, 'directory') else Path(rt.config.directory)
                    (Path(path) / 'v2-semantic-contracts.json').write_text(json.dumps(self.contracts, indent=2))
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
                        menu_match = self.semantic_compatibility(po, live)
                        self.context['semantic_decisions'].append(dict(classification=menu_match.classification.value, evidence=menu_match.evidence))
                        if not menu_match.allowed:
                            raise SemanticMismatch("Portal semantics changed")
                        if menu_match.classification.value == 'adaptable':
                            self.context['rebindings'].append('semantic-contract-validated')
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
                matching=decision.evidence, semantic_matching=trace.get('semantic_evidence', []), trace_id=trace.get('id'),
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
            definition = DropdownGenerator.generate(trace)
            if definition:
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

    def semantic_compatibility(self, po, live):
        old = self.contracts.get(po['source_trace_id'])
        new = live.get('semantic_contract')
        def reject(reason):
            return Match(Compatibility.INCOMPATIBLE, {'semantic_rejection': reason, 'recorded': old, 'observed': new})
        if not old or not new:
            return reject('missing-cold-contract')
        if old['owner_count'] != 1 or new['owner_count'] != 1:
            return reject('ambiguous-component-owner')
        if old.get('root_role', '') != new.get('root_role', ''):
            return reject('changed-root-role')
        if (old['owner_tag'], old['owner_role']) != (new['owner_tag'], new['owner_role']):
            return reject('changed-owner-contract')
        if not {old['portal_role'], new['portal_role']} <= {'dialog','menu','listbox'}:
            return reject('unsupported-portal-role')
        if any(o['role'] != 'option' or o['disabled'] or o['nested'] or not o.get('name_consistent', True) for o in old['options'] + new['options']):
            return reject('incompatible-option-contract')
        inventory = lambda c: Counter(normalized_name(o['name']) for o in c['options'])
        if inventory(old) != inventory(new) or not inventory(new) or '' in inventory(new) or any(n != 1 for n in inventory(new).values()):
            return reject('missing-added-or-ambiguous-options')
        changed = (po['features']['menu_structure'] != live['menu_structure'] or
            [o['name'] for o in old['options']] != [o['name'] for o in new['options']])
        return Match(Compatibility.ADAPTABLE if changed else Compatibility.COMPATIBLE, {'semantic_inventory_equal': True, 'unique_owner': True,
            'formatting_only_names': True, 'postconditions_required': True})
