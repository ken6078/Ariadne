"""Evidence-driven BDD workflow planner.

This module turns observed routes, structured widgets, and graph context into
small task-oriented scenarios.  It intentionally avoids app-specific route
tables: scenarios must be justified by evidence already observed in the run.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Sequence
from urllib.parse import urljoin, urlparse

from .graph_plan_context import family_key


_COMMIT_RE = re.compile(
    r"\b(save|submit|create|add|send|apply|confirm|approve|reject|accept|update)\b",
    re.IGNORECASE,
)
_CREATE_RE = re.compile(
    r"\b(add|new|create|invite|request|apply|start|open)\b",
    re.IGNORECASE,
)
_DETAIL_RE = re.compile(r"\b(edit|detail|view|manage|open)\b", re.IGNORECASE)
_NAV_NEGATIVE_RE = re.compile(
    r"\b(cancel|back|close|delete|remove|reset|logout|sign out|login|sign in)\b",
    re.IGNORECASE,
)
_ROLE_WORDS = {"admin", "account", "user", "employee", "staff", "manager", "guest"}
_NOISE_SEGMENTS = {
    "",
    "home",
    "login",
    "logout",
    "admin",
    "account",
    "settings",
    "manage",
    "edit",
    "new",
    "create",
    "add",
    "list",
}


@dataclass(frozen=True)
class BDDWorkflowPlan:
    """A compact, serializable BDD plan plus executable next-action hints."""

    feature: str
    scenario: str
    given: List[str] = field(default_factory=list)
    when: List[str] = field(default_factory=list)
    then: List[str] = field(default_factory=list)
    testcase_steps: List[Dict[str, Any]] = field(default_factory=list)
    motivation: str = ""
    evidence: List[str] = field(default_factory=list)
    next_actions: List[Dict[str, Any]] = field(default_factory=list)
    confidence: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "feature": self.feature,
            "scenario": self.scenario,
            "given": self.given,
            "when": self.when,
            "then": self.then,
            "testcase_steps": self.testcase_steps,
            "motivation": self.motivation,
            "evidence": self.evidence,
            "next_actions": self.next_actions,
            "confidence": round(float(self.confidence or 0.0), 3),
        }


def plan_bdd_workflows(
    *,
    graph_context: Dict[str, Any] | None,
    structured_snapshot: Dict[str, Any] | None,
    current_url: str = "",
    recent_failures: Sequence[Dict[str, Any]] | None = None,
    current_role: str = "",
    enable_logic_templates: bool = True,
    max_scenarios: int = 3,
) -> List[BDDWorkflowPlan]:
    """Infer task-oriented BDD scenarios from current evidence.

    The output is deliberately short.  It is meant to be consumed by a runtime
    opportunity window, not to become a long-lived global plan.
    """

    graph_context = graph_context or {}
    structured_snapshot = structured_snapshot or {}
    recent_failures = recent_failures or []
    families = _collect_families(graph_context, current_url=current_url)
    resources = _resource_names(families)
    roles = _role_names(families)
    actions = _next_action_candidates(
        current_url=current_url or str(graph_context.get("current_url") or ""),
        graph_context=graph_context,
        structured_snapshot=structured_snapshot,
        recent_failures=recent_failures,
    )
    logic_hints = _logic_task_hints(
        current_url=current_url or str(graph_context.get("current_url") or ""),
        current_role=current_role,
        graph_context=graph_context,
        structured_snapshot=structured_snapshot,
        recent_failures=recent_failures,
    ) if enable_logic_templates else []
    if not actions and not logic_hints:
        return []

    plans: List[BDDWorkflowPlan] = []
    primary = resources[0] if resources else "business object"
    secondary = resources[1] if len(resources) > 1 else "related object"
    role_text = " and ".join(roles[:2]) if roles else "available user roles"
    evidence = _evidence_lines(graph_context, structured_snapshot, families, actions)
    confidence = _confidence(graph_context, structured_snapshot, actions, roles, resources)

    for hint in logic_hints:
        hint_actions = list(hint.get("next_actions") or [])
        if not hint_actions:
            continue
        plans.append(BDDWorkflowPlan(
            feature=str(hint.get("feature") or "Workflow intent"),
            scenario=str(hint.get("scenario") or "Complete an inferred unfinished workflow"),
            given=list(hint.get("given") or [
                f"The current role is {current_role or 'unknown'}.",
                f"The current page belongs to {family_key(current_url)}.",
            ]),
            when=list(hint.get("when") or [
                "The agent follows the dependency-aware next step.",
            ]),
            then=list(hint.get("then") or [
                "The page should reveal a new state, validation result, or coverage delta.",
            ]),
            testcase_steps=_testcase_steps(
                hint_actions[:3],
                roles=[current_role] if current_role else roles,
                scenario=str(hint.get("testcase") or "logic_template"),
            ),
            motivation=str(hint.get("motivation") or "Template inferred an unfinished task before LLM escalation."),
            evidence=evidence + list(hint.get("evidence") or []),
            next_actions=hint_actions[:3],
            confidence=min(0.98, confidence + float(hint.get("confidence_boost") or 0.12)),
        ))

    if _has_form_or_commit(structured_snapshot, actions):
        testcase_steps = _testcase_steps(
            actions[:3],
            roles=roles,
            scenario="complete_current_workflow",
        )
        plans.append(BDDWorkflowPlan(
            feature=f"{primary.title()} workflow",
            scenario=f"Complete the current {primary} workflow from observed form controls",
            given=[
                f"The run has observed {role_text}.",
                f"The current page belongs to {family_key(current_url)}.",
            ],
            when=[
                "The agent completes the visible form or workflow control.",
                "The agent follows the resulting state transition instead of repeating local clicks.",
            ],
            then=[
                "A new state, URL, or coverage delta should be observed.",
                "No-gain outcomes should cool down this workflow family.",
            ],
            testcase_steps=testcase_steps,
            motivation="Current evidence exposes a commit-capable workflow surface.",
            evidence=evidence,
            next_actions=actions[:3],
            confidence=confidence + 0.05,
        ))

    frontier_actions = [a for a in actions if a.get("kind") in {"bdd_frontier", "bdd_open_create", "bdd_open_detail"}]
    if frontier_actions:
        testcase_steps = _testcase_steps(
            frontier_actions[:3],
            roles=roles,
            scenario="follow_lifecycle_frontier",
        )
        plans.append(BDDWorkflowPlan(
            feature=f"{primary.title()} lifecycle",
            scenario=f"Connect {primary} setup to {secondary} usage through observed routes",
            given=[
                f"The graph contains observed families: {', '.join(families[:5])}.",
                "Some related route families remain underexplored.",
            ],
            when=[
                "The agent opens a frontier or detail route that belongs to the lifecycle.",
                "The agent prefers routes with workflow nouns over generic navigation.",
            ],
            then=[
                "The lifecycle should reveal a follow-up form, table, status, or action.",
                "If no useful signal appears, the route family is cooled down.",
            ],
            testcase_steps=testcase_steps,
            motivation="Graph context suggests a cross-page business lifecycle rather than another local click.",
            evidence=evidence,
            next_actions=frontier_actions[:3],
            confidence=confidence,
        ))

    if len(roles) >= 2:
        testcase_steps = _testcase_steps(
            actions[:3],
            roles=roles,
            scenario="cross_role_workflow",
        )
        plans.append(BDDWorkflowPlan(
            feature="Cross-role workflow",
            scenario=f"Exercise a {primary} workflow across {roles[0]} and {roles[1]} perspectives",
            given=[
                f"The observed route graph contains role-like areas: {', '.join(roles[:3])}.",
                f"The workflow appears to involve {primary}.",
            ],
            when=[
                f"The agent advances the {roles[0]} side of the workflow.",
                f"The agent later checks the {roles[1]} side for the resulting state.",
            ],
            then=[
                "Role-specific pages should expose different workflow branches.",
                "Coverage should increase only if the role transition opens new behavior.",
            ],
            testcase_steps=testcase_steps,
            motivation="A cross-role lifecycle is likely when multiple role namespaces are observed.",
            evidence=evidence,
            next_actions=actions[:3],
            confidence=max(0.0, confidence - 0.05),
        ))

    plans.sort(key=lambda item: (float(item.confidence), len(item.next_actions)), reverse=True)
    return plans[: max(1, int(max_scenarios or 1))]


def _collect_families(graph_context: Dict[str, Any], *, current_url: str) -> List[str]:
    families: List[str] = []
    if current_url:
        families.append(family_key(current_url))
    for key in (
        "productive_families",
        "frontier_hints",
        "high_visit_families",
        "dead_end_families",
    ):
        for item in graph_context.get(key) or []:
            if isinstance(item, dict):
                family = str(item.get("family") or family_key(str(item.get("url") or "")))
                if family:
                    families.append(family)
    return _dedupe(families)


def _resource_names(families: Iterable[str]) -> List[str]:
    names: List[str] = []
    for family in families:
        for segment in str(family or "").strip("/").split("/"):
            clean = segment.lower().replace("-", "_")
            if not clean or clean.startswith(":") or clean in _NOISE_SEGMENTS or clean in _ROLE_WORDS:
                continue
            if clean.endswith("s") and len(clean) > 3:
                clean = clean[:-1]
            names.append(clean.replace("_", " "))
    return _dedupe(names)[:5]


def _role_names(families: Iterable[str]) -> List[str]:
    roles: List[str] = []
    for family in families:
        for segment in str(family or "").strip("/").split("/"):
            clean = segment.lower().replace("-", "_")
            if clean in _ROLE_WORDS:
                roles.append(clean)
    return _dedupe(roles)


def _next_action_candidates(
    *,
    current_url: str,
    graph_context: Dict[str, Any],
    structured_snapshot: Dict[str, Any],
    recent_failures: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    actions: List[Dict[str, Any]] = []
    blocked_targets = {
        str((failure or {}).get("target") or "")
        for failure in recent_failures[-12:]
        if str((failure or {}).get("abstraction") or "") in {"frontier_no_progress", "toggle_no_commit"}
    }
    for element in structured_snapshot.get("elements") or []:
        if not isinstance(element, dict) or element.get("disabled"):
            continue
        text = _element_text(element)
        if not text or _NAV_NEGATIVE_RE.search(text):
            continue
        selector = str(element.get("selector") or "").strip()
        href = str(element.get("href") or "").strip()
        tag = str(element.get("tag") or "").lower()
        role = str(element.get("role") or "").lower()
        input_type = str(element.get("type") or "").lower()
        is_button = tag == "button" or role == "button" or input_type in {"button", "submit"}
        is_link = tag == "a" and bool(href)
        if is_button and selector and _COMMIT_RE.search(text):
            actions.append(_action(
                kind="bdd_commit",
                action_name="click",
                target=selector,
                selector=selector,
                text=text,
                reason="BDD current scenario has a commit-capable control",
                score=95,
            ))
        elif is_link and (_CREATE_RE.search(text) or _CREATE_RE.search(href)):
            target = _canonical_url(current_url, href)
            actions.append(_action(
                kind="bdd_open_create",
                action_name="navigate",
                target=target,
                selector=selector,
                text=text,
                reason="BDD lifecycle needs a create/request/setup route",
                score=90,
            ))
        elif is_link and (_DETAIL_RE.search(text) or _DETAIL_RE.search(href)):
            target = _canonical_url(current_url, href)
            actions.append(_action(
                kind="bdd_open_detail",
                action_name="navigate",
                target=target,
                selector=selector,
                text=text,
                reason="BDD lifecycle needs a detail/manage route",
                score=82,
            ))

    for hint in graph_context.get("frontier_hints") or []:
        if not isinstance(hint, dict):
            continue
        url = str(hint.get("url") or "").strip()
        if not url or url in blocked_targets:
            continue
        family = str(hint.get("family") or family_key(url))
        score = 80 + min(10, int(hint.get("max_element_count") or 0))
        actions.append(_action(
            kind="bdd_frontier",
            action_name="navigate",
            target=_canonical_url(current_url, url),
            selector="",
            text=family,
            reason="BDD planner selected an underexplored lifecycle frontier",
            score=score,
        ))

    deduped: Dict[str, Dict[str, Any]] = {}
    for action in actions:
        key = f"{action.get('action_name')}|{action.get('target')}"
        if key not in deduped or int(action.get("score", 0)) > int(deduped[key].get("score", 0)):
            deduped[key] = action
    return sorted(deduped.values(), key=lambda item: int(item.get("score", 0)), reverse=True)


def _logic_task_hints(
    *,
    current_url: str,
    current_role: str,
    graph_context: Dict[str, Any],
    structured_snapshot: Dict[str, Any],
    recent_failures: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    """Infer unfinished workflow tasks from cheap before/after logic templates.

    The hints are deliberately rule-based.  They give the agent a concrete
    motivation before we spend LLM budget, and they keep the output grounded in
    role, route, graph frontier, and visible widget evidence.
    """

    url = str(current_url or "")
    role = str(current_role or "").strip().lower()
    family = family_key(url)
    elements = [item for item in structured_snapshot.get("elements") or [] if isinstance(item, dict)]
    text_blob = " ".join(_element_text(item).lower() for item in elements)
    hints: List[Dict[str, Any]] = []

    account_like = role in {"account", "user", "employee", "staff"} or "/account" in family
    admin_like = role in {"admin", "administrator", "owner", "manager"} or "/admin" in family

    if account_like:
        hints.extend(_account_logic_hints(url, family, graph_context, elements, text_blob))
    if admin_like:
        hints.extend(_admin_logic_hints(url, family, graph_context, elements, text_blob))
    hints.extend(_generic_dependency_hints(url, family, graph_context, elements, recent_failures))

    deduped: Dict[str, Dict[str, Any]] = {}
    for hint in hints:
        actions = [a for a in hint.get("next_actions") or [] if isinstance(a, dict) and a.get("target")]
        if not actions:
            continue
        hint["next_actions"] = actions
        key = f"{actions[0].get('action_name')}|{actions[0].get('kind')}|{actions[0].get('target')}"
        old = deduped.get(key)
        if not old or _hint_score(hint) > _hint_score(old):
            deduped[key] = hint
    return sorted(deduped.values(), key=_hint_score, reverse=True)[:4]


def _account_logic_hints(
    url: str,
    family: str,
    graph_context: Dict[str, Any],
    elements: Sequence[Dict[str, Any]],
    text_blob: str,
) -> List[Dict[str, Any]]:
    hints: List[Dict[str, Any]] = []
    if "/account/requests/absence-edit" in family:
        commit = _find_commit_action(elements, url, preferred=("continue", "submit", "save", "next"))
        field_signal = _selector_text_blob(elements)
        missing = [
            name for name, needles in {
                "begin date": ("begin", "start", "adbsencebegindate", "absencebegindate"),
                "begin hour": ("beginhour", "absencebeginhour", "start hour"),
                "end date": ("end", "adbsenceenddate", "absenceenddate"),
                "end hour": ("endhour", "absenceendhour"),
            }.items()
            if not any(needle in field_signal for needle in needles)
        ]
        if commit:
            hints.append({
                "feature": "Account absence request",
                "scenario": "Complete the account absence request with date and hour dependencies",
                "motivation": "Role template sees an unfinished account absence form; fill date/hour dependencies before pressing Continue.",
                "given": [
                    "The active role is an account-like user.",
                    "The current route is the absence request edit workflow.",
                ],
                "when": [
                    "Required request period controls are filled before the continuation button is used.",
                    "The agent avoids unrelated navigation until this form outcome is observed.",
                ],
                "then": [
                    "The workflow should advance to review, validation, or a request list state.",
                ],
                "evidence": [
                    "logic_template=account_absence_request_form",
                    f"missing_field_signals={', '.join(missing) if missing else 'none'}",
                ],
                "next_actions": [_boost_action(commit, kind="bdd_logic_commit", score=112, reason="Dependency-aware account absence form continuation")],
                "confidence_boost": 0.22,
            })
    elif "/account/requests/workperiod-recover-edit" in family:
        commit = _find_commit_action(elements, url, preferred=("continue", "submit", "save", "next"))
        if commit:
            hints.append({
                "feature": "Account workperiod recovery request",
                "scenario": "Complete the account workperiod recovery form with period dependencies",
                "motivation": "Role template sees a workperiod recovery form; complete period fields before submit/continue.",
                "evidence": ["logic_template=account_workperiod_recover_form"],
                "next_actions": [_boost_action(commit, kind="bdd_logic_commit", score=108, reason="Dependency-aware workperiod recovery continuation")],
                "confidence_boost": 0.18,
            })
    elif "/account/requests" in family or "/home" in family:
        request_action = _frontier_or_link_action(
            graph_context,
            elements,
            url,
            preferred_fragments=(
                "/account/requests/absence-edit",
                "/account/requests/workperiod-recover-edit",
                "/account/requests",
            ),
            text_patterns=("absence", "request", "workperiod", "recover", "new", "add"),
            kind="bdd_logic_frontier",
            reason="Account role has an unfinished request lifecycle candidate",
            score=104,
        )
        if request_action:
            hints.append({
                "feature": "Account request lifecycle",
                "scenario": "Start or continue an account request workflow before broad local clicks",
                "motivation": "Account role likely has unfinished request tasks; choose request workflow entry before generic navigation.",
                "evidence": ["logic_template=account_request_lifecycle"],
                "next_actions": [request_action],
                "confidence_boost": 0.18,
            })
    if "/account/calendar" in family and ("request" in text_blob or "absence" in text_blob):
        action = _frontier_or_link_action(
            graph_context,
            elements,
            url,
            preferred_fragments=("/account/requests", "/account/requests/absence-edit"),
            text_patterns=("request", "absence", "new", "add"),
            kind="bdd_logic_frontier",
            reason="Calendar evidence suggests a request workflow follow-up",
            score=98,
        )
        if action:
            hints.append({
                "feature": "Account calendar to request workflow",
                "scenario": "Use calendar evidence to reach a request workflow",
                "motivation": "Calendar pages often expose request creation or review links; follow that workflow instead of repeating calendar controls.",
                "evidence": ["logic_template=account_calendar_request_link"],
                "next_actions": [action],
                "confidence_boost": 0.12,
            })
    return hints


def _admin_logic_hints(
    url: str,
    family: str,
    graph_context: Dict[str, Any],
    elements: Sequence[Dict[str, Any]],
    text_blob: str,
) -> List[Dict[str, Any]]:
    hints: List[Dict[str, Any]] = []
    if any(path in family for path in ("/admin/invitation-edit", "/admin/department-edit", "/admin/user-edit")):
        commit = _find_commit_action(elements, url, preferred=("save", "send", "create", "update", "submit"))
        if commit:
            resource = "invitation" if "invitation" in family else "department" if "department" in family else "user"
            hints.append({
                "feature": f"Admin {resource} workflow",
                "scenario": f"Complete the admin {resource} edit/create workflow",
                "motivation": f"Admin role is on a {resource} form; complete the form outcome before switching context.",
                "evidence": [f"logic_template=admin_{resource}_form"],
                "next_actions": [_boost_action(commit, kind="bdd_logic_commit", score=106, reason=f"Complete admin {resource} form outcome")],
                "confidence_boost": 0.16,
            })
    elif "/admin/requests" in family and any(word in text_blob for word in ("approve", "reject", "accept", "pending")):
        action = _find_commit_action(elements, url, preferred=("approve", "reject", "accept", "confirm"))
        if action:
            hints.append({
                "feature": "Admin request review",
                "scenario": "Exercise an admin-side request decision",
                "motivation": "Admin request list exposes decision controls; use one to cover the reviewer branch.",
                "evidence": ["logic_template=admin_request_decision"],
                "next_actions": [_boost_action(action, kind="bdd_logic_commit", score=105, reason="Exercise admin request decision branch")],
                "confidence_boost": 0.15,
            })
    else:
        action = _frontier_or_link_action(
            graph_context,
            elements,
            url,
            preferred_fragments=("/admin/requests", "/admin/users", "/admin/invitations", "/admin/departments"),
            text_patterns=("request", "user", "invite", "department", "new", "add"),
            kind="bdd_logic_frontier",
            reason="Admin role has an unfinished management workflow candidate",
            score=96,
        )
        if action:
            hints.append({
                "feature": "Admin management lifecycle",
                "scenario": "Continue an admin management workflow before local repetition",
                "motivation": "Admin role should connect list, create/edit, and review pages; choose a management workflow entry.",
                "evidence": ["logic_template=admin_management_lifecycle"],
                "next_actions": [action],
                "confidence_boost": 0.10,
            })
    return hints


def _generic_dependency_hints(
    url: str,
    family: str,
    graph_context: Dict[str, Any],
    elements: Sequence[Dict[str, Any]],
    recent_failures: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    hints: List[Dict[str, Any]] = []
    failure_labels = {
        str((failure or {}).get("abstraction") or "")
        for failure in recent_failures[-10:]
        if isinstance(failure, dict)
    }
    commit = _find_commit_action(elements, url, preferred=("continue", "next", "submit", "save", "apply", "send"))
    has_inputs = any(str(item.get("tag") or "").lower() in {"input", "select", "textarea"} for item in elements)
    if commit and has_inputs:
        reason = "Visible form has input dependencies before commit"
        if failure_labels:
            reason += f"; recent_failures={','.join(sorted(failure_labels)[:3])}"
        hints.append({
            "feature": "Dependency-aware form workflow",
            "scenario": f"Complete visible form dependencies on {family}",
            "motivation": "The page has form inputs and a commit control; finish the current form before broad exploration.",
            "evidence": ["logic_template=generic_form_dependencies", f"recent_failure_labels={','.join(sorted(failure_labels)) or 'none'}"],
            "next_actions": [_boost_action(commit, kind="bdd_logic_commit", score=96, reason=reason)],
            "confidence_boost": 0.08,
        })
    frontier = _frontier_or_link_action(
        graph_context,
        elements,
        url,
        preferred_fragments=("/new", "/create", "/edit", "/requests", "/users", "/invitations"),
        text_patterns=("new", "create", "add", "edit", "request", "invite", "manage"),
        kind="bdd_logic_frontier",
        reason="Generic lifecycle template found an unfinished create/edit frontier",
        score=88,
    )
    if frontier:
        hints.append({
            "feature": "Generic lifecycle frontier",
            "scenario": "Open a likely unfinished create/edit workflow",
            "motivation": "Route and widget evidence suggest a lifecycle entry point that broad BFS may not prioritize.",
            "evidence": ["logic_template=generic_lifecycle_frontier"],
            "next_actions": [frontier],
            "confidence_boost": 0.06,
        })
    return hints


def _find_commit_action(
    elements: Sequence[Dict[str, Any]],
    current_url: str,
    *,
    preferred: Sequence[str],
) -> Dict[str, Any] | None:
    best: Dict[str, Any] | None = None
    preferred_words = tuple(word.lower() for word in preferred)
    for element in elements:
        if element.get("disabled"):
            continue
        selector = str(element.get("selector") or "").strip()
        if not selector:
            continue
        tag = str(element.get("tag") or "").lower()
        role = str(element.get("role") or "").lower()
        input_type = str(element.get("type") or "").lower()
        if tag != "button" and role != "button" and input_type not in {"button", "submit"}:
            continue
        text = _element_text(element)
        lower = text.lower()
        if not any(word in lower for word in preferred_words) and not _COMMIT_RE.search(text):
            continue
        score = 96 + sum(3 for word in preferred_words if word in lower)
        action = _action(
            kind="bdd_logic_commit",
            action_name="click",
            target=selector,
            selector=selector,
            text=text,
            reason="Dependency template selected a commit control",
            score=score,
        )
        if best is None or int(action.get("score", 0)) > int(best.get("score", 0)):
            best = action
    return best


def _frontier_or_link_action(
    graph_context: Dict[str, Any],
    elements: Sequence[Dict[str, Any]],
    current_url: str,
    *,
    preferred_fragments: Sequence[str],
    text_patterns: Sequence[str],
    kind: str,
    reason: str,
    score: int,
) -> Dict[str, Any] | None:
    fragments = tuple(fragment.lower() for fragment in preferred_fragments)
    patterns = tuple(pattern.lower() for pattern in text_patterns)
    best: Dict[str, Any] | None = None
    for element in elements:
        href = str(element.get("href") or "").strip()
        if not href:
            continue
        text = _element_text(element)
        target = _canonical_url(current_url, href)
        haystack = f"{text} {href} {target}".lower()
        if not any(fragment in haystack for fragment in fragments) and not any(pattern in haystack for pattern in patterns):
            continue
        action = _action(
            kind=kind,
            action_name="navigate",
            target=target,
            selector=str(element.get("selector") or ""),
            text=text,
            reason=reason,
            score=score + (8 if any(fragment in haystack for fragment in fragments) else 0),
        )
        if best is None or int(action.get("score", 0)) > int(best.get("score", 0)):
            best = action
    for hint in graph_context.get("frontier_hints") or []:
        if not isinstance(hint, dict):
            continue
        url = str(hint.get("url") or "")
        family = str(hint.get("family") or family_key(url))
        haystack = f"{url} {family}".lower()
        if not any(fragment in haystack for fragment in fragments):
            continue
        action = _action(
            kind=kind,
            action_name="navigate",
            target=_canonical_url(current_url, url),
            selector="",
            text=family,
            reason=reason,
            score=score + 10 + min(6, int(hint.get("max_element_count") or 0)),
        )
        if best is None or int(action.get("score", 0)) > int(best.get("score", 0)):
            best = action
    return best


def _boost_action(action: Dict[str, Any], *, kind: str, score: int, reason: str) -> Dict[str, Any]:
    boosted = dict(action)
    boosted["kind"] = kind
    boosted["score"] = max(score, int(boosted.get("score", 0) or 0))
    boosted["reason"] = reason
    boosted["cooldown_keys"] = [
        f"{kind}|{family_key(str(boosted.get('target') or ''))}",
        f"{kind}|{str(boosted.get('target') or '')}",
    ]
    return boosted


def _selector_text_blob(elements: Sequence[Dict[str, Any]]) -> str:
    return " ".join(
        str(item.get(key) or "").lower()
        for item in elements
        for key in ("selector", "id", "name", "placeholder", "aria_label", "text")
    )


def _hint_score(hint: Dict[str, Any]) -> float:
    actions = hint.get("next_actions") or []
    top = max([int((action or {}).get("score") or 0) for action in actions if isinstance(action, dict)] or [0])
    return top + float(hint.get("confidence_boost") or 0.0) * 100.0


def _action(
    *,
    kind: str,
    action_name: str,
    target: str,
    selector: str,
    text: str,
    reason: str,
    score: int,
) -> Dict[str, Any]:
    return {
        "kind": kind,
        "action_name": action_name,
        "target": str(target or ""),
        "selector": str(selector or ""),
        "text": str(text or "")[:140],
        "reason": reason,
        "score": int(score),
        "cooldown_keys": [
            f"{kind}|{family_key(str(target or ''))}",
            f"{kind}|{str(target or '')}",
        ],
    }


def _testcase_steps(
    actions: Sequence[Dict[str, Any]],
    *,
    roles: Sequence[str],
    scenario: str,
) -> List[Dict[str, Any]]:
    testcase: List[Dict[str, Any]] = []
    primary_role = roles[0] if roles else "current"
    secondary_role = roles[1] if len(roles) > 1 else primary_role
    if scenario == "cross_role_workflow" and len(roles) > 1:
        testcase.append({
            "role": primary_role,
            "intent": "advance the producer side of the observed workflow",
            "expected_signal": "new state, changed table, or coverage gain",
        })
        testcase.append({
            "role": secondary_role,
            "intent": "inspect or continue the consumer/reviewer side of the workflow",
            "expected_signal": "role-specific route, pending item, or coverage gain",
        })
    for action in actions:
        testcase.append({
            "role": primary_role,
            "intent": str(action.get("reason") or action.get("kind") or "exercise workflow action"),
            "action_name": str(action.get("action_name") or ""),
            "target": str(action.get("target") or ""),
            "expected_signal": "line/branch gain, new URL, or new raw state",
        })
    return testcase[:5]


def _element_text(element: Dict[str, Any]) -> str:
    return " ".join(
        str(element.get(key) or "")
        for key in ("text", "aria_label", "title", "placeholder", "name", "id", "selector", "href")
    ).strip()


def _canonical_url(current_url: str, raw_url: str) -> str:
    url = urljoin(str(current_url or ""), str(raw_url or "").strip())
    parsed = urlparse(url)
    if parsed.scheme and parsed.netloc and not parsed.path and parsed.fragment:
        return f"{parsed.scheme}://{parsed.netloc}/#{parsed.fragment}"
    return url


def _has_form_or_commit(structured_snapshot: Dict[str, Any], actions: Sequence[Dict[str, Any]]) -> bool:
    page_type = str(structured_snapshot.get("page_type") or "").upper()
    return "FORM" in page_type or any(action.get("kind") == "bdd_commit" for action in actions)


def _evidence_lines(
    graph_context: Dict[str, Any],
    structured_snapshot: Dict[str, Any],
    families: Sequence[str],
    actions: Sequence[Dict[str, Any]],
) -> List[str]:
    evidence = [
        f"current_family={graph_context.get('current_family') or (families[0] if families else '')}",
        f"loop_risk={graph_context.get('loop_risk') or 'unknown'}",
        f"page_type={structured_snapshot.get('page_type') or 'unknown'}",
        f"element_count={structured_snapshot.get('element_count') or len(structured_snapshot.get('elements') or [])}",
    ]
    if families:
        evidence.append(f"families={', '.join(families[:6])}")
    if actions:
        evidence.append("next_actions=" + ", ".join(str(a.get("kind") or "") for a in actions[:4]))
    return evidence


def _confidence(
    graph_context: Dict[str, Any],
    structured_snapshot: Dict[str, Any],
    actions: Sequence[Dict[str, Any]],
    roles: Sequence[str],
    resources: Sequence[str],
) -> float:
    score = 0.35
    if graph_context.get("frontier_hints"):
        score += 0.15
    if graph_context.get("productive_families"):
        score += 0.10
    if _has_form_or_commit(structured_snapshot, actions):
        score += 0.18
    if roles:
        score += 0.08
    if len(resources) >= 2:
        score += 0.06
    if actions:
        score += min(0.12, len(actions) * 0.03)
    return min(0.95, score)


def _dedupe(values: Iterable[str]) -> List[str]:
    seen: set[str] = set()
    result: List[str] = []
    for value in values:
        clean = str(value or "").strip()
        if not clean or clean in seen:
            continue
        seen.add(clean)
        result.append(clean)
    return result
