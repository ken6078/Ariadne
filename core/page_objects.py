"""Opt-in evidence-backed Page Objects; type-and-commit and scoped calendar operations.

No browser, planner, resource pool or coverage implementation is replaced. Raw
input values stay transient unless synthetic-fixture capture is explicitly enabled.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agent_framework import ActionCommand

SCHEMA_PATH = Path(__file__).resolve().parents[1] / "resources/page_objects/po.schema.json"
STEPS = [{"action": "fill", "target": "anchor", "value": "{{value}}"},
         {"action": "press", "target": "anchor", "key": "Enter"}]
PRE = ["anchor-visible", "anchor-editable", "component-compatible", "no-visible-errors"]
POST = ["committed-value-visible", "commit-changed-state", "same-page", "no-visible-errors"]
_SECRET = re.compile(r"password|passwd|secret|token|auth|credential|api.?key|credit.?card|ssn|email|phone|address|username|account", re.I)


def validate_po(po: dict) -> None:
    if po.get("component_type") == "workflow":
        from core.workflow_objects import validate_workflow
        validate_workflow(po)
        return
    from jsonschema import Draft202012Validator
    Draft202012Validator(json.loads(SCHEMA_PATH.read_text())).validate(po)
    if po.get("component_type") == "date-picker":
        from jsonschema import ValidationError
        targets = [step["target"] for step in po["steps"]]
        if targets[0] != "anchor" or targets[-1] != "date" or any(
                target not in {"year", "month"} for target in targets[1:-1]):
            raise ValidationError("DatePicker steps must open, adjust year/month, then select date")


def _write(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    temp.replace(path)


@dataclass(frozen=True)
class POConfig:
    record: bool = False
    generate: bool = False
    reuse: bool = False
    directory: str = "output/page_objects"
    generator_mode: str = "rules"

    @classmethod
    def from_env(cls) -> "POConfig":
        def enabled(name):
            return os.environ.get(name, "0").lower() in {"1", "true", "yes", "on"}
        mode = os.environ.get("PO_GENERATOR_MODE", "rules").lower()
        if mode not in {"rules", "llm", "hybrid"}:
            raise ValueError("PO_GENERATOR_MODE must be rules, llm or hybrid")
        return cls(enabled("PO_TRACE_ENABLED"), enabled("PO_GENERATION_ENABLED"),
                   enabled("PO_REUSE_ENABLED"), os.environ.get("PO_DIRECTORY", "output/page_objects"), mode)

    @property
    def active(self):
        return self.record or self.generate or self.reuse


# A privacy projection, not page HTML: only structural features and booleans are
# returned. Secret-bearing components are ineligible, including sibling fields.
_PROBE = r"""(el, value) => {
    const root = el.closest('[role="group"], fieldset, [data-po-component]') || el.parentElement;
    if (!root || root === document.body || root === document.documentElement) return null;
    const visible = e => { const r=e.getBoundingClientRect(); const s=getComputedStyle(e);
        return r.width>0 && r.height>0 && s.visibility!=='hidden' && s.display!=='none'; };
    const secret = /password|passwd|secret|token|auth|credential|api.?key|credit.?card|ssn|email|phone|address|username|account/i;
    const inputs = [el, ...root.querySelectorAll('input,textarea,select')];
    const sensitive = inputs.some(e => secret.test([e.type,e.name,e.id,e.autocomplete,e.getAttribute('aria-label')].join(' ')));
    const errors = [...root.querySelectorAll('[role="alert"], [aria-invalid="true"]')]
        .some(e => visible(e) && (e.getAttribute('aria-invalid')==='true' || e.innerText.trim()));
    const shape = [...root.querySelectorAll('*')].map(e=>e.tagName.toLowerCase());
    const text = root.innerText || '';
    // Never return text. Only whether a caller's parameter is now visibly committed.
    const committed = !!value && text.split(/\n/).some(t => t.trim()===value);
    return {features: {tag:el.tagName.toLowerCase(), type:el.type||'', role:el.getAttribute('role')||'',
        root_tag:root.tagName.toLowerCase(), root_role:root.getAttribute('role')||'', shape},
        visible:visible(el), editable:!el.disabled && !el.readOnly && ['INPUT','TEXTAREA'].includes(el.tagName),
        sensitive, errors, value_matches:!!value && el.value===value,
        committed_matches:committed, valid:!el.validity || el.validity.valid,
        // IDs live only in memory, for rejecting mixed-component sequences.
        component_id: root.id || (root.__poTraceId ||= 'po-' + (window.__poTraceSeq=(window.__poTraceSeq||0)+1))};
}"""


class TraceRecorder:
    def __init__(self, directory: Path):
        self.directory = directory
        self.sequence = 0

    def save(self, trace: dict) -> None:
        _write(self.directory / "traces" / (trace["id"] + ".json"), trace)

    def action(self, *, action: str, task_id: str, selector: str, before: dict | None,
               after: dict | None, page_before: str, page_after: str, success: bool,
               validated: bool, parameterized: bool, sensitive: bool, resource_refs: list[str], key: str = "",
               commit_events: bool = True, component_id: str = "",
               binding: dict | None = None, parameters: dict | None = None, api_evidence: list | None = None, application_failure: bool = False,
               actual_target: dict | None = None, input_value: str | None = None, target_owned: bool | None = None) -> dict:
        self.sequence += 1
        def state(probe):
            return {k: v for k, v in (probe or {}).items() if k not in {"component_id", "sensitive"}}
        record = {
            "sequence": self.sequence, "action": action,
            "timestamp": time.time(),
            "target": "interactive anchor", "locator": selector if not sensitive else "[redacted]",
            "parameters": {"value": "{{value}}"} if parameterized and not sensitive else {},
            "page_before": page_before, "page_after": page_after,
            "before": state(before) if not sensitive else {}, "after": state(after) if not sensitive else {},
            "execution_success": bool(success), "validated": bool(validated),
            "validation_evidence": "DOM postcondition satisfied" if validated else "unvalidated or failed",
            "task_id": task_id, "resource_refs": resource_refs if not sensitive else [],
            "sensitive": sensitive,
            "component_id": component_id if not sensitive else "[redacted]",
        }
        if api_evidence is not None and not sensitive:
            record["api_evidence"] = api_evidence
            record["application_failure"] = application_failure
        if binding is not None and not sensitive:
            record["binding"] = binding
            record["target"] = binding["kind"]
        if parameters is not None and not sensitive:
            record["parameters"] = parameters
        if not sensitive:
            if actual_target is not None:record['actual_target']=actual_target
            if target_owned is not None:record['target_owned']=target_owned
            if input_value is not None and os.environ.get('PO_CAPTURE_SYNTHETIC_VALUES')=='1':record['input_value']=input_value
        if action == "press":
            record["key"] = key if key in {"Enter", "ControlOrMeta+A", "Backspace"} else "unsupported"
        if action == "fill":
            record["commit_events"] = commit_events
        self.directory.mkdir(parents=True, exist_ok=True)
        with (self.directory / "actions.jsonl").open("a") as stream:
            stream.write(json.dumps(record, sort_keys=True) + "\n")
        return record


class TraceAnalyzer:
    """Recognize evidenced contiguous component operations; dispatch calendars separately."""
    @staticmethod
    def analyze_observations(observations, verify):
        """Segment actual owned-form browser observations with an external oracle."""
        from core.form_objects import FormObservationAnalyzer
        return FormObservationAnalyzer.traces(observations, verify)

    @staticmethod
    def qualifies(trace: dict) -> bool:
        if trace.get("component_type") == "date-picker":
            from core.date_picker_objects import DatePickerAnalyzer
            return DatePickerAnalyzer.qualifies(trace)
        if trace.get("component_type") == "dropdown":
            from core.dropdown_objects import DropdownAnalyzer
            return DropdownAnalyzer.qualifies(trace)
        if trace.get("component_type") == "multi-step-form":
            from core.form_objects import FormAnalyzer
            return FormAnalyzer.qualifies(trace)
        actions = trace.get("actions", [])
        if len(actions) != 2 or [a["action"] for a in actions] != ["fill", "press"]:
            return False
        a, b = actions
        return (all(x["execution_success"] and x["validated"] and not x["sensitive"] for x in actions)
                and b.get("key") == "Enter" and a["sequence"] + 1 == b["sequence"]
                and a["task_id"] == b["task_id"] and a["locator"] == b["locator"]
                and bool(a.get("component_id")) and a["component_id"] == b.get("component_id")
                and a["page_before"] == a["page_after"] == b["page_before"] == b["page_after"]
                and a["before"].get("features") == b["before"].get("features")
                and a["before"].get("visible") is True and a["before"].get("editable") is True
                and not a["before"].get("errors") and not b["after"].get("errors")
                and a["after"].get("value_matches") is True and a["after"].get("valid") is True
                and not a["before"].get("value_matches") and not b["before"].get("committed_matches")
                and b["after"].get("committed_matches") is True
                and a.get("parameters") == {"value": "{{value}}"})


class POGenerator:
    @staticmethod
    def generate_many(trace, *, config=None, backend_generator=None):
        """Formal generation dispatch. Workflow candidates bypass FormAnalyzer.

        No replay is authorized here. Existing generate() remains the stable
        rule compiler used by component callers and frozen experiments.
        """
        config = config or POConfig.from_env()
        if not config.generate:
            return []
        output = []
        if config.generator_mode in {'llm', 'hybrid'} and 'workflow_index' in trace:
            from core.workflow_objects import WorkflowGenerator
            generator = backend_generator or WorkflowGenerator()
            output = generator.generate(trace['workflow_index'])
        if not output and config.generator_mode in {'rules', 'hybrid'}:
            # A privacy index is not a legacy component trace. A fallback needs
            # actual component evidence, and may legitimately produce nothing.
            rule_trace = trace.get('rule_trace', trace)
            try:
                po = POGenerator.generate(rule_trace)
            except (KeyError, TypeError, ValueError):
                po = None
            if po:
                output = [po]
                if backend_generator is not None:
                    backend_generator.report.update(source='rules', status='generated', fallback=True)
        return output

    @staticmethod
    def generate(trace: dict) -> dict | None:
        if trace.get("component_type") == "date-picker":
            from core.date_picker_objects import DatePickerGenerator
            return DatePickerGenerator.generate(trace)
        if trace.get("component_type") == "dropdown":
            from core.dropdown_objects import DropdownGenerator
            return DropdownGenerator.generate(trace)
        if trace.get("component_type") == "multi-step-form":
            from core.form_objects import FormGenerator
            return FormGenerator.generate(trace)
        if not TraceAnalyzer.qualifies(trace):
            return None
        features = trace["actions"][0]["before"]["features"]
        commit_events = trace["actions"][0].get("commit_events", True)
        identity = json.dumps({"features": features, "steps": STEPS, "fill_commit_events": commit_events}, sort_keys=True)
        po = {"id": hashlib.sha256(identity.encode()).hexdigest()[:16], "name": "TypeAndCommit",
              "component_type": "type-and-commit", "tags": ["input", "type-and-commit"],
              "description": "Fill an observed input and commit its value with Enter.",
              "features": features, "parameters": ["value"], "locators": {"anchor": ":scope"},
              "fill_commit_events": commit_events,
              "steps": STEPS, "preconditions": PRE, "postconditions": POST,
              "source_trace_id": trace["id"], "confidence": 0.95}
        validate_po(po)
        return po


class PORepository:
    """Single-process storage with context-scoped exclusions and retained lineage."""
    def __init__(self, directory: Path):
        self.path = Path(directory) / "repository.json"
        self.entries = json.loads(self.path.read_text()) if self.path.exists() else {}
        for entry in self.entries.values():
            validate_po(entry["definition"])
            entry.setdefault("bindings", {})
            # Legacy quarantine did not establish definition defects. Preserve it
            # as history, then permit revalidation under the scoped policy.
            if entry.get("unreliable") and not entry.get("definition_defects"):
                entry["legacy_unreliable"] = True
                entry["unreliable"] = False

    def save(self, po: dict) -> None:
        validate_po(po)
        entry = self.entries.setdefault(po["id"], {"definition": po, "generation_history": [],
                      "reuse_history": [], "successes": 0, "failures": 0, "unreliable": False})
        if po["source_trace_id"] not in entry["generation_history"]:
            entry["generation_history"].append(po["source_trace_id"])
            entry.setdefault("generation_sources", []).append(dict(
                source_trace_id=po["source_trace_id"],
                source=po.get("provenance", {}).get("source", "rules")))
        self.flush()

    def flush(self):
        _write(self.path, self.entries)

    def search(self, *, tags: list[str] | None = None, component_type: str | None = None) -> list[dict]:
        return [e["definition"] for e in self.entries.values()
                if (not tags or set(tags) <= set(e["definition"]["tags"]))
                and (not component_type or component_type == e["definition"]["component_type"])]

    def match(self, features: dict, component_type: str = "type-and-commit", context=None) -> dict | None:
        from core.po_context import compare_features
        candidates = []
        for e in self.entries.values():
            po = e["definition"]
            if po["component_type"] == "workflow":
                continue
            decision = compare_features(po["features"], features)
            if (po["component_type"] == component_type and po["confidence"] >= .9
                    and decision.allowed and self.available(po["id"], context)):
                candidates.append((decision.classification != 'compatible', po))
        return sorted(candidates, key=lambda item: item[0])[0][1] if candidates else None

    def match_workflow(self, name, *, aut):
        from core.workflow_objects import digest
        from core.semantic_identity import canonical_semantic_name
        context = digest(aut)
        return [e['definition'] for e in self.entries.values()
                if e['definition'].get('component_type') == 'workflow'
                and canonical_semantic_name(e['definition']['name']) == canonical_semantic_name(name)
                and e['definition']['lifecycle']['status'] == 'replay-verified'
                and context in e['definition']['lifecycle']['verified_contexts']
                and self.available(e['definition']['id'], context)]

    def workflow_result(self, po, success, context, reason, trace_id, *, reuse):
        validate_po(po)
        entry = self.entries[po['id']]
        entry['definition'] = json.loads(json.dumps(po))
        event = dict(success=success, context=context, reason=reason, source_trace_id=trace_id,
                     time=time.time(), kind='reuse' if reuse else 'validation')
        entry.setdefault('validation_history', []).append(event)
        if reuse:
            self.replay_result(po['id'], success, 'workflow', reason, context=context,
                               evidence={'source_trace_id': trace_id})
        else:
            self.flush()

    def available(self, po_id, context=None):
        entry = self.entries[po_id]
        binding = entry.get("bindings", {}).get(context, {}) if context else {}
        return not entry["unreliable"] and binding.get("retry_after", 0) <= time.time()

    def revalidate_context(self, context, reason='environment-changed'):
        """Explicit invalidation by an environment observer; preserve old events."""
        for entry in self.entries.values():
            binding = entry.get('bindings', {}).get(context)
            if binding:
                binding['retry_after'] = 0
                binding.setdefault('revalidations', []).append(dict(time=time.time(), reason=reason))
        self.flush()

    def replay_result(self, po_id: str, success: bool, task_id: str, reason: str,
                      *, context=None, evidence=None, definition_defect=False):
        e = self.entries[po_id]
        if e["definition"].get("component_type") == "workflow" and (
                e["definition"]["lifecycle"]["status"] != "replay-verified" or
                context not in e["definition"]["lifecycle"]["verified_contexts"]):
            raise ValueError("Workflow candidate validation is not reuse")
        e["successes" if success else "failures"] += 1
        event = {"time": time.time(), "task_id": task_id, "success": success,
                 "reason": reason, "context": context, "evidence": evidence or {},
                 "source_trace_id": e["definition"]["source_trace_id"]}
        e["reuse_history"].append(event)
        if context:
            binding = e.setdefault("bindings", {}).setdefault(context, {})
            binding.update(last_result=event, retry_after=0 if success else time.time()+30)
        # Explicit causal evidence, reproduced in three distinct contexts, is
        # required. Ordinary runtime failures never assert a definition defect.
        if definition_defect and context and reason == 'semantic_incompatibility' and evidence and evidence.get('definition_invariant'):
            defects = e.setdefault("definition_defects", {})
            defects[context] = event
            e["unreliable"] = len(defects) >= 3
        self.flush()


class PageObjectRuntime:
    def __init__(self, driver: Any, config: POConfig):
        self.driver, self.config = driver, config
        self.recorder = TraceRecorder(Path(config.directory))
        self.repository = PORepository(Path(config.directory))
        self._pending: dict | None = None
        self._replaying = False
        self._validation: dict[int, bool] = {}
        self._replay_actions = []
        self.last_outcome = None
        from core.date_picker_objects import DatePickerRuntime
        self.date_picker = DatePickerRuntime(self)
        from core.dropdown_objects import DropdownRuntime
        self.dropdown = DropdownRuntime(self)
        from core.form_objects import FormRuntime
        self.form = FormRuntime(self)
        from core.workflow_objects import WorkflowRuntime
        self.workflow = WorkflowRuntime(self)
        from core.automatic_workflows import create_automatic
        self.automatic = create_automatic(self)

    def probe(self, selector: str, value: str = "") -> dict | None:
        try:
            locator = self.driver.page.locator(selector)
            if locator.count() != 1:
                return None
            return locator.evaluate(_PROBE, value)
        except Exception:
            return None

    def page_id(self) -> str:
        # Hash the full URL (including SPA fragments) in memory; never serialize
        # URLs that can contain user data or session credentials.
        return hashlib.sha256(self.driver.page.url.encode()).hexdigest()[:16]

    def execute(self, command: ActionCommand, execute):
        if self.form.context is not None:
            return self.form.execute(command, execute)
        if self.dropdown.context is not None:
            return self.dropdown.execute(command, execute)
        if self.date_picker.context is not None:
            return self.date_picker.execute(command, execute)
        action = command.action_name.lower()
        selector = str(command.params.get("selector") or command.params.get("target") or "")
        value = str(command.params.get("value", command.params.get("text", "")))
        if action == "press" and self._pending:
            value = self._pending["value"]
        before = self.probe(selector, value) if selector else None
        page_before = self.page_id()
        # Keep action errors in the original executor's ActionResult contract.
        result = execute(command)
        after = self.probe(selector, value) if selector else None
        page_after = self.page_id()
        sensitive = bool(_SECRET.search(selector) or not before or not after
                         or before.get("sensitive") or after.get("sensitive"))
        extra = getattr(result, "extra", {}) or {}
        requests = extra.get("api_requests", [])
        execution_ok = result.success and not extra.get("has_api_failure") and not any(
            getattr(r, "failed", False) or getattr(r, "status", 0) >= 400 for r in requests)
        valid = bool(not sensitive and execution_ok and page_before == page_after and not before["errors"] and not after["errors"])
        if action == "fill":
            valid = bool(valid and before["editable"] and before["visible"] and after["value_matches"]
                         and after["valid"] and not before["value_matches"])
        elif action == "press":
            valid = bool(valid and after["committed_matches"] and not before["committed_matches"])
        else:
            valid = False
        # Do not copy unknown metadata or result strings into persistent traces.
        task_id = str(command.goal_id)
        if value:
            task_id = task_id.replace(value, "{{value}}")
            selector = selector.replace(value, "{{value}}")
        record = self.recorder.action(action=action, task_id=task_id, selector=selector,
            before=before, after=after, page_before=page_before, page_after=page_after,
            success=result.success, validated=valid, parameterized=action == "fill",
            sensitive=sensitive, resource_refs=[ref for ref in command.params.get("resource_refs", [])
                if isinstance(ref, str) and re.fullmatch(r"[A-Z_]{1,64}", ref)
                and not re.search(r"PASSWORD|SECRET|TOKEN|CREDENTIAL|AUTH", ref)], key=command.params.get("key", ""),
            api_evidence=[dict(method=getattr(r, 'method', ''), status=getattr(r, 'status', 0),
                failed=getattr(r, 'failed', False)) for r in requests],
            application_failure=bool(extra.get('has_api_failure')),
            commit_events=bool(command.params.get("commit_events", True)),
            component_id=hashlib.sha256((page_before + str((before or {}).get("component_id", ""))).encode()).hexdigest()[:16])
        if self._replaying:
            self._replay_actions.append(record)
        self._validation = {self.recorder.sequence - 1: self._validation.get(self.recorder.sequence - 1, False),
                            self.recorder.sequence: valid}
        previous, self._pending = self._pending, None
        if action == "fill" and valid:
            self._pending = {"record": record, "value": value, "component": before["component_id"]}
        elif action == "press" and previous and valid and before["component_id"] == previous["component"]:
            trace = {"id": uuid.uuid4().hex, "actions": [previous["record"], record]}
            if TraceAnalyzer.qualifies(trace):
                self.recorder.save(trace)
                if self.config.generate and not self._replaying:
                    for po in POGenerator.generate_many(trace, config=self.config):
                        self.repository.save(po)
        return result

    def try_reuse(self, selector: str, value: str, task_id: str, resource_refs: list[str] | None = None) -> bool:
        if not self.config.reuse or self._replaying:
            return False
        before = self.probe(selector, value)
        if (not before or before["sensitive"] or _SECRET.search(selector) or not before["visible"]
                or not before["editable"] or before["errors"] or before["committed_matches"] or before["value_matches"]):
            return False
        from core.po_context import context_key, classify_failure, persistence_outcome, Failure, NetworkEvidence
        context = context_key(self.page_id(), selector, before['features'], value)
        po = self.repository.match(before["features"], context=context)
        if not po:
            return False
        validate_po(po)
        self._pending = None
        self._replaying = True
        success = False
        page_before = self.page_id()
        start_sequence = self.recorder.sequence
        self._replay_actions = []
        error = None
        network = NetworkEvidence(self.driver.page)
        network.__enter__()
        try:
            for step in po["steps"]:
                params = {"selector": selector, "resource_refs": resource_refs or []}
                if step["action"] == "fill":
                    params["value"] = value
                    params["commit_events"] = po["fill_commit_events"]
                else:
                    params["key"] = step["key"]
                result = self.driver.execute(ActionCommand(task_id, step["action"], params))
                if not result.success or not self._validation.get(self.recorder.sequence, False):
                    break
            else:
                after = self.probe(selector, value)
                # Both per-action evidence and final postconditions must pass.
                success = bool(after and not after["errors"] and after["committed_matches"]
                    and page_before == self.page_id() and self.recorder.sequence == start_sequence + 2
                    and self._last_trace_valid(start_sequence))
        except Exception as exc:
            error = exc
            success = False
        finally:
            network.__exit__()
            persistence = persistence_outcome(self.driver, self._replay_actions + [{'api_evidence': network.requests}])
            reason = 'postconditions-passed' if success else classify_failure(self._replay_actions, error).value
            if success and persistence in {'failed', 'uncertain'}:
                success = False
                reason = Failure.APPLICATION.value if persistence == 'failed' else Failure.UNCERTAIN.value
            self.last_outcome = dict(completed=success, persistence=persistence, failure=None if success else reason)
            self._replaying = False
            self._pending = None
            safe_task_id = task_id.replace(value, "{{value}}") if value else task_id
            self.repository.replay_result(po["id"], success, safe_task_id, reason,
                context=context, evidence=dict(action_sequences=[a['sequence'] for a in self._replay_actions],
                exception_type=type(error).__name__ if error else None, persistence=persistence))
        return success

    def _last_trace_valid(self, start_sequence: int) -> bool:
        # In-memory evidence from the just executed commands; do not trust a
        # success flag from an earlier trace or infer success from input value alone.
        return all(self._validation.get(n, False) for n in (start_sequence + 1, start_sequence + 2))
