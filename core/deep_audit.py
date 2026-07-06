"""DeepAuditManager — post-exploration ISP-driven branch blasting.

After the normal exploration phase exhausts its coverage stall budget,
DeepAudit kicks in with a structured 4-phase approach:

Phase 1 (Abstraction): Simplify the WebGraph, extract form context
Phase 2 (LLM Orchestration): Generate ISP extreme test plans via LLM
Phase 3 (Execution): Replay ISP plans with state resets
Phase 4 (Report): Produce audit_report.json with delta analysis
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, TYPE_CHECKING
from urllib.parse import urlparse

from core.logging import _log, _think
from core.llm_field_classifier import (
    LLMFieldClassifier,
    get_llm_field_classifier,
    clear_llm_field_classifier,
)

if TYPE_CHECKING:
    from main import AgentContext
    from agent_framework.core import DirectedGraph, StateNode
    from agent_framework.interaction_tree import InteractionTree
    from agent_framework.ports import ActionCommand
    from core.llm_service import LLMFormService


# ---------------------------------------------------------------------------
# Phase 1: Graph simplification & form context extraction
# ---------------------------------------------------------------------------

# Patterns that collapse parameterised URL segments
_PARAM_PATTERNS = [
    (re.compile(r"/\d+(/|$)"), r"/{id}\1"),         # /users/edit/3/ → /users/edit/{id}/
    (re.compile(r"\?.*$"), ""),                       # strip query strings
    (re.compile(r"#.*$"), ""),                        # strip fragments
]


def _normalise_url_template(url: str) -> str:
    """Collapse a concrete URL into a template for dedup."""
    parsed = urlparse(url or "")
    fragment = parsed.fragment or ""
    spa_prefix = ""
    if fragment.startswith("!/"):
        spa_prefix = "#!"
        fragment = fragment[1:]
    elif fragment.startswith("/"):
        spa_prefix = "#"
    if spa_prefix:
        route_path = fragment.split("?", 1)[0]
        route_path = _PARAM_PATTERNS[0][0].sub(_PARAM_PATTERNS[0][1], route_path)
        base = parsed._replace(query="", fragment="").geturl().rstrip("/")
        return f"{base}{spa_prefix}{route_path}".rstrip("/")
    for pat, repl in _PARAM_PATTERNS:
        url = pat.sub(repl, url)
    return url.rstrip("/")


@dataclass
class SimplifiedPage:
    """One unique page template in the simplified graph."""
    url_template: str
    concrete_urls: List[str] = field(default_factory=list)
    shortest_path_steps: int = 0          # BFS distance from root
    shortest_path_edges: List[str] = field(default_factory=list)  # URL sequence
    has_form: bool = False
    form_context: Optional["FormContext"] = None

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "url_template": self.url_template,
            "concrete_urls": self.concrete_urls[:5],
            "shortest_path_steps": self.shortest_path_steps,
            "has_form": self.has_form,
        }
        if self.form_context:
            d["form_context"] = self.form_context.to_dict()
        return d


@dataclass
class FormContext:
    """Semantic summary of a form obtained during exploration."""
    page_title: str = ""
    page_url: str = ""
    field_names: List[str] = field(default_factory=list)
    field_labels: List[str] = field(default_factory=list)
    field_types: List[str] = field(default_factory=list)
    known_constraints: List[str] = field(default_factory=list)
    prior_test_results: List[Dict[str, Any]] = field(default_factory=list)
    # Mutation-Aware ISP: captured from live DOM enrichment (Phase 1.5)
    select_options: Dict[str, List[Dict[str, str]]] = field(default_factory=dict)
    existing_values: Dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "page_title": self.page_title,
            "page_url": self.page_url,
            "fields": [
                {"name": n, "label": l, "type": t}
                for n, l, t in zip(self.field_names, self.field_labels, self.field_types)
            ],
            "known_constraints": self.known_constraints,
            "prior_failures": len(self.prior_test_results),
        }
        if self.select_options:
            d["select_options"] = {
                k: [{"value": o.get("value", ""), "text": o.get("text", "")} for o in opts[:10]]
                for k, opts in self.select_options.items()
            }
        if self.existing_values:
            d["existing_values"] = self.existing_values
        return d


@dataclass
class SimplifiedGraph:
    """Compressed representation of the exploration WebGraph."""
    pages: Dict[str, SimplifiedPage] = field(default_factory=dict)
    input_pages: Dict[str, SimplifiedPage] = field(default_factory=dict)  # subset with forms
    total_states_original: int = 0
    total_states_simplified: int = 0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_states_original": self.total_states_original,
            "total_states_simplified": self.total_states_simplified,
            "input_pages_count": len(self.input_pages),
            "input_pages": {k: v.to_dict() for k, v in self.input_pages.items()},
        }


def simplify_web_graph(
    site_map: "DirectedGraph",
    aut_url: str,
) -> SimplifiedGraph:
    """Phase 1a: Compress the WebGraph using regex URL merging.

    - Merges similar URLs (e.g. /post/1, /post/2 → /post/{id})
    - Removes duplicate navigation paths
    - Keeps only the shortest path to each InputPage
    """
    result = SimplifiedGraph(total_states_original=len(site_map.states))

    # Parse AUT host:port to filter out irrelevant states
    from urllib.parse import urlparse
    aut_parsed = urlparse(aut_url)
    aut_netloc = aut_parsed.netloc  # e.g. "localhost:3001"

    # Group states by URL template
    template_groups: Dict[str, List["StateNode"]] = defaultdict(list)
    for uid, sn in site_map.states.items():
        if not sn.url:
            continue
        parsed = urlparse(sn.url)
        if parsed.netloc != aut_netloc:
            continue  # Skip cross-AUT contamination
        tpl = _normalise_url_template(sn.url)
        template_groups[tpl].append(sn)

    # BFS shortest path from root
    root_hash = None
    for uid, sn in site_map.states.items():
        if sn.url and aut_netloc in sn.url:
            if root_hash is None or sn.url.rstrip("/") == aut_url.rstrip("/"):
                root_hash = uid
    distances: Dict[str, int] = {}
    if root_hash:
        distances = _bfs_distances(site_map, root_hash)

    for tpl, nodes in template_groups.items():
        concrete_urls = sorted(set(sn.url for sn in nodes if sn.url))
        has_form = any(
            any(e.tag in ("input", "textarea", "select")
                for e in (sn.elements or []))
            for sn in nodes
        )
        # Shortest BFS distance among all concrete nodes
        min_dist = min(
            (distances.get(sn.ui_hash, 9999) for sn in nodes),
            default=9999,
        )
        page = SimplifiedPage(
            url_template=tpl,
            concrete_urls=concrete_urls,
            shortest_path_steps=min_dist,
            has_form=has_form,
        )
        result.pages[tpl] = page
        if has_form:
            result.input_pages[tpl] = page

    result.total_states_simplified = len(result.pages)
    _log("DeepAudit", f"Graph simplified: {result.total_states_original} → "
         f"{result.total_states_simplified} templates, "
         f"{len(result.input_pages)} input pages")
    return result


def _bfs_distances(site_map: "DirectedGraph", root: str) -> Dict[str, int]:
    """BFS shortest distance from root to all reachable nodes."""
    from collections import deque
    visited: Dict[str, int] = {root: 0}
    queue = deque([root])
    while queue:
        cur = queue.popleft()
        dist = visited[cur]
        for _edge, neighbor in site_map._adjacency.get(cur, []):
            if neighbor not in visited:
                visited[neighbor] = dist + 1
                queue.append(neighbor)
    return visited


def extract_form_context(
    site_map: "DirectedGraph",
    interaction_tree: "InteractionTree",
    simplified: SimplifiedGraph,
    aut_url: str,
    llm_service: Optional["LLMFormService"] = None,
) -> SimplifiedGraph:
    """Phase 1b: Extract semantic form context for each InputPage.

    Enriches SimplifiedGraph.input_pages with FormContext including:
    - Page title, field names, labels, types
    - Known validation constraints from failure history
    """
    from urllib.parse import urlparse
    aut_parsed = urlparse(aut_url)
    aut_netloc = aut_parsed.netloc

    # Build lookup: URL → StateNode
    # Prefer the node with the FEWEST total elements that still has at least
    # one input field.  This avoids picking post-redirect dashboard states
    # that carry modal/overlay elements from unrelated forms.
    url_to_node: Dict[str, "StateNode"] = {}
    for uid, sn in site_map.states.items():
        if not sn.url:
            continue
        parsed = urlparse(sn.url)
        if parsed.netloc != aut_netloc:
            continue
        has_inputs = any(
            e.tag in ("input", "textarea", "select")
            for e in (sn.elements or [])
        )
        existing = url_to_node.get(sn.url)
        if not existing:
            url_to_node[sn.url] = sn
        else:
            ex_inputs = any(
                e.tag in ("input", "textarea", "select")
                for e in (existing.elements or [])
            )
            sn_count = len(sn.elements or [])
            ex_count = len(existing.elements or [])
            # Prefer: has-inputs over no-inputs, then fewest elements
            if has_inputs and not ex_inputs:
                url_to_node[sn.url] = sn
            elif has_inputs == ex_inputs and sn_count < ex_count and sn_count > 0:
                url_to_node[sn.url] = sn

    # Failure history by form_state_hash
    fail_hist = interaction_tree._failure_history if interaction_tree else {}

    for tpl, page in simplified.input_pages.items():
        # Find the best concrete node for this template (fewest elements with inputs)
        best_node = None
        best_has_inputs = False
        best_count = float('inf')
        for url in page.concrete_urls:
            node = url_to_node.get(url)
            if not node:
                continue
            n_inputs = sum(1 for e in (node.elements or []) if e.tag in ("input", "textarea", "select"))
            n_total = len(node.elements or [])
            has = n_inputs > 0
            if not best_node:
                best_node = node
                best_has_inputs = has
                best_count = n_total
            elif has and not best_has_inputs:
                best_node = node
                best_has_inputs = has
                best_count = n_total
            elif has == best_has_inputs and n_total < best_count and n_total > 0:
                best_node = node
                best_has_inputs = has
                best_count = n_total

        if not best_node:
            continue

        # Extract form fields
        input_fields = [
            e for e in (best_node.elements or [])
            if e.tag in ("input", "textarea", "select")
        ]

        field_names = []
        field_labels = []
        field_types = []
        constraints = []

        for ff in input_fields:
            name = ff.selector  # Use CSS selector as canonical field identifier
            # Derive a human-readable label from the selector
            if ff.selector.startswith('#'):
                # #email_inp → "email inp"
                semantic = ff.selector[1:].replace('_', ' ').replace('-', ' ')
            elif 'name=' in ff.selector:
                # input[name="email"] → "email"
                m = re.search(r'name=["\']?(\w+)', ff.selector)
                semantic = m.group(1).replace('_', ' ') if m else ff.selector
            else:
                semantic = ff.selector
            # For selects, don't use option text as label
            if ff.tag == 'select':
                label = semantic
            else:
                # Use text only if it looks like a real label (short, no newlines)
                text = (ff.text or "").strip()
                if text and '\n' not in text and len(text) < 50:
                    label = text
                else:
                    label = semantic
            ftype = ff.element_type or ff.tag
            field_names.append(name)
            field_labels.append(label)
            field_types.append(ftype)

        # Gather prior failure messages
        prior_failures = []
        for fsh, failures in fail_hist.items():
            for fl in failures:
                if any(best_node.url and best_node.url in str(fl.get("input_values", ""))
                       for _ in [1]):
                    prior_failures.append(fl)

        page.form_context = FormContext(
            page_title=best_node.url or tpl,
            page_url=best_node.url or page.concrete_urls[0] if page.concrete_urls else "",
            field_names=field_names,
            field_labels=field_labels,
            field_types=field_types,
            known_constraints=constraints,
            prior_test_results=prior_failures[:5],
        )

    enriched = sum(1 for p in simplified.input_pages.values() if p.form_context)
    _log("DeepAudit", f"Form context extracted for {enriched}/{len(simplified.input_pages)} input pages")

    # --- LLM classification for UNKNOWN fields ---
    # When static rules can't classify a field, call LLM to determine role + fill values
    classifier = get_llm_field_classifier()
    llm_svc = llm_service  # passed as parameter from DeepAuditManager.run()

    unknown_count = 0
    classified_count = 0
    for tpl, page in simplified.input_pages.items():
        if not page.form_context:
            continue
        fc = page.form_context
        # Find fields without clear semantic labels
        unknown_fields = []
        known_roles = []
        for fn, fl, ft in zip(fc.field_names, fc.field_labels, fc.field_types):
            # Check if this field would be classified as UNKNOWN by static rules
            bare = fn.lstrip('#').replace('_', ' ').replace('-', ' ').lower()
            # Simple check: if label == bare selector text → likely unknown
            if bare == fl.lower() and ft in ('text', 'textarea', ''):
                unknown_fields.append({
                    "name": fn,
                    "type": ft,
                    "label": fl,
                    "placeholder": "",
                })
            else:
                known_roles.append(fl)

        if unknown_fields:
            unknown_count += len(unknown_fields)
            classifications = classifier.classify_fields(
                unknown_fields=unknown_fields,
                page_url=fc.page_url,
                page_title=fc.page_title,
                known_fields=known_roles,
                llm_service=llm_svc,
                aut_url=aut_url,
            )
            # Update field labels with LLM-classified roles
            new_labels = list(fc.field_labels)
            for i, (fn, ft) in enumerate(zip(fc.field_names, fc.field_types)):
                key = classifier._field_key(fn, ft)
                if key in classifications:
                    cls = classifications[key]
                    new_labels[i] = cls.semantic_role
                    classified_count += 1
            fc.field_labels = new_labels

    if unknown_count > 0:
        _log("DeepAudit", f"LLM classified {classified_count}/{unknown_count} unknown fields across pages")

    # --- Deduplication pass: remove global/modal fields ---
    # Fields that appear in many templates are likely from global overlays/modals
    # (e.g. leave-request modal fields appearing on /login, /calendar, /users).
    if enriched > 1:
        field_template_count: Dict[str, int] = defaultdict(int)
        for tpl, page in simplified.input_pages.items():
            if page.form_context:
                for fn in page.form_context.field_names:
                    field_template_count[fn] += 1

        threshold = max(3, enriched // 2)  # field appearing in >=50% of pages (min 3) → global
        global_fields = {fn for fn, cnt in field_template_count.items() if cnt >= threshold}

        if global_fields:
            _log("DeepAudit", f"Identified {len(global_fields)} global/modal fields (appear in {threshold}+ pages)")
            for tpl, page in simplified.input_pages.items():
                if not page.form_context:
                    continue
                fc = page.form_context
                # Keep only page-specific fields
                filtered = [
                    (n, l, t) for n, l, t
                    in zip(fc.field_names, fc.field_labels, fc.field_types)
                    if n not in global_fields
                ]
                if filtered:
                    fc.field_names = [x[0] for x in filtered]
                    fc.field_labels = [x[1] for x in filtered]
                    fc.field_types = [x[2] for x in filtered]
                # else: page only had global fields — leave form_context but empty fields
                # (rule-based plan will skip pages with no field_names)

    return simplified


# ---------------------------------------------------------------------------
# Phase 1.5: Live DOM enrichment for Mutation-Aware ISP
# ---------------------------------------------------------------------------

def enrich_form_context_live(
    ctx: "AgentContext",
    simplified: SimplifiedGraph,
    budget_seconds: int = 60,
) -> SimplifiedGraph:
    """Phase 1.5: Navigate to input pages, scan live DOM for select options & existing values.

    Enables Mutation-Aware ISP by feeding real application data to the LLM,
    upgrading the approach from black-box to grey-box testing.
    """
    from agent_framework.ports import ActionCommand

    browser = ctx.runtime.browser
    start = time.time()
    enriched = 0

    for tpl, page in simplified.input_pages.items():
        if time.time() - start > budget_seconds:
            _log("DeepAudit", f"Live enrichment budget exhausted after {enriched} pages")
            break

        if not page.form_context:
            continue
        url = page.form_context.page_url
        if not url:
            continue

        try:
            browser.execute(ActionCommand(
                goal_id="enrich_scan",
                action_name="navigate",
                params={"url": url},
            ))
            time.sleep(0.5)

            pw_page = getattr(browser, 'page', None)
            if not pw_page:
                continue

            live_fields = _scan_live_fields(pw_page)
            if not live_fields:
                continue

            # Merge select options into FormContext
            for lf in live_fields:
                opts = lf.get("options")
                sel = lf.get("selector", "")
                if opts and sel:
                    page.form_context.select_options[sel] = opts

            # Capture existing/default values
            existing = _scan_existing_values(pw_page)
            if existing:
                page.form_context.existing_values = existing

            enriched += 1
        except Exception as e:
            _log("DeepAudit", f"  Enrichment failed for {url}: {e}")

    _log("DeepAudit", f"Live DOM enrichment: {enriched}/{len(simplified.input_pages)} pages scanned")
    return simplified


def _scan_existing_values(page) -> Dict[str, str]:
    """Scan the live DOM for current/default values of all visible form fields."""
    try:
        return page.evaluate("""() => {
            const results = {};
            const inputs = document.querySelectorAll('input, textarea, select');
            for (const el of inputs) {
                if (!el.offsetParent && el.type !== 'hidden') continue;
                if (el.type === 'hidden') continue;
                const rect = el.getBoundingClientRect();
                if (rect.width === 0 && rect.height === 0) continue;

                let selector = '';
                if (el.id) selector = '#' + el.id;
                else if (el.name) selector = el.tagName.toLowerCase() + '[name="' + el.name + '"]';
                else continue;

                if (el.tagName === 'SELECT') {
                    const sel = el.options[el.selectedIndex];
                    results[selector] = sel ? sel.text.trim() : '';
                } else {
                    results[selector] = el.value || '';
                }
            }
            return results;
        }""") or {}
    except Exception:
        return {}


# ---------------------------------------------------------------------------
# Phase 2: ISP test plan generation via LLM
# ---------------------------------------------------------------------------

_ISP_SYSTEM_PROMPT = """You are a senior QA automation expert generating an ISP (Input Space Partitioning) test plan.

CRITICAL RULES:
1. You MUST ONLY use page_url values from the "valid_urls" list provided below.  DO NOT invent URLs.
2. You MUST ONLY use field keys from the "fields" arrays provided for each page.  Use the EXACT "selector" string as the key in input_values.
3. You MUST generate tests for EVERY page in the input. Do NOT skip any page.
4. Generate 3-4 tests per page.

For each page, generate tests focusing on:
- boundary: extreme values (very long strings, empty, min/max)
- omission: required fields left empty (submit with all fields blank)
- injection: special characters, HTML tags, SQL patterns
- type_error: wrong data types (text in number fields, invalid dates)

## MUTATION-AWARE TESTING (Grey-Box):
If "select_options" is provided for a page, you MUST generate MUTATION tests:
- Select a VALID option from the dropdown, combine with INVALID values in other fields
- Try the FIRST and LAST option values (boundary of valid set)
- If options represent categories/types, test ALL category-specific validation paths
- Example: if department dropdown has ["Engineering", "HR", "Sales"], generate one test per department

If "existing_values" is provided, generate DUPLICATE/CONFLICT tests:
- Try submitting the SAME values that already exist (test uniqueness constraints)
- Try slight modifications of existing values (e.g., existing name + " copy")
- If a date field has a current value, test dates before and after it

Each test item MUST contain:
- page_url: one of the valid URLs (EXACT match required)
- test_name: descriptive test name
- test_category: one of "boundary"|"conflict"|"permission"|"injection"|"omission"|"type_error"|"mutation"|"duplicate"
- input_values: { "exact_selector": "test_value" } — keys MUST be the exact selector strings from the fields list
- expected_behavior: "validation_error" | "success" | "redirect"

IMPORTANT: All values in input_values MUST be plain JSON strings. Do NOT use JavaScript expressions like "a".repeat(256). Write the actual string, e.g. "aaaaaaa..." (500 chars).

Output ONLY a JSON array of test objects, nothing else."""


@dataclass
class ISPTestCase:
    """One ISP-generated test case."""
    page_url: str
    test_name: str
    test_category: str
    input_values: Dict[str, str]
    expected_behavior: str
    # Execution results (filled during Phase 3)
    executed: bool = False
    actual_result: str = ""
    coverage_delta_line: float = 0.0
    coverage_delta_branch: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "page_url": self.page_url,
            "test_name": self.test_name,
            "test_category": self.test_category,
            "input_values": self.input_values,
            "expected_behavior": self.expected_behavior,
            "executed": self.executed,
            "actual_result": self.actual_result,
            "coverage_delta_line": self.coverage_delta_line,
            "coverage_delta_branch": self.coverage_delta_branch,
        }


@dataclass
class SequentialISPTestCase:
    """Multi-step ISP test sequence for stateful branch coverage.

    Many backend branches only trigger when the system is in a specific state
    (e.g., 'insufficient balance' after setting balance=0, 'duplicate' after
    creating an existing record). This dataclass represents a sequence of
    ordered steps that must be executed in succession.
    """
    sequence_name: str
    description: str
    steps: List[ISPTestCase] = field(default_factory=list)
    # Execution results
    executed: bool = False
    actual_result: str = ""
    coverage_delta_line: float = 0.0
    coverage_delta_branch: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return {
            "sequence_name": self.sequence_name,
            "description": self.description,
            "steps": [s.to_dict() for s in self.steps],
            "executed": self.executed,
            "actual_result": self.actual_result,
            "coverage_delta_line": self.coverage_delta_line,
            "coverage_delta_branch": self.coverage_delta_branch,
        }


_SEQUENTIAL_ISP_PROMPT = """You are a senior QA expert generating MULTI-STEP test sequences that require STATE CHANGES across pages.

Many backend branches only trigger when the system is in a specific state. Single-page tests cannot reach them.

VALID PAGES, FIELDS, AND EXISTING DATA:
{pages_json}

EXAMPLES OF STATEFUL SEQUENCES:
- "Set leave balance to 0, then request 1 day of leave" → triggers 'insufficient balance' branch
- "Disable a feature in settings, then try to use it" → triggers 'feature disabled' branch
- "Create an employee named X, then create another with the same name" → triggers 'duplicate name' branch
- "Approve a request, then try to approve it again" → triggers 'already processed' branch
- "Submit a form successfully, then immediately re-submit the same form" → triggers 'duplicate submission' branch
- "Set start date after end date" → triggers 'invalid date range' branch

RULES:
1. ONLY use page_url values from the valid_urls list above. Do NOT invent URLs.
2. ONLY use field selectors from the fields list of each page.
3. Generate 3-5 sequences, each with 2-3 steps.
4. All values in input_values MUST be plain JSON strings.
5. Each step should be on a VALID page — cross-page sequences are the goal.

Each sequence MUST contain:
- sequence_name: descriptive name
- description: what state-dependent branch this targets
- steps: array of step objects, each with:
  - page_url: valid URL from the list
  - test_name: descriptive step name
  - test_category: "stateful"|"duplicate"|"conflict"|"permission"
  - input_values: {{ "exact_selector": "test_value" }}
  - expected_behavior: "validation_error"|"success"|"redirect"

Output ONLY a JSON array of sequence objects, nothing else."""


def generate_isp_plan(
    simplified: SimplifiedGraph,
    llm_service: "LLMFormService",
    aut_url: str,
    max_tests_per_page: int = 8,
) -> List[ISPTestCase]:
    """Phase 2: Use LLM to generate ISP extreme test plans.

    Returns a list of ISPTestCase objects ready for Phase 3 execution.
    """
    if not llm_service or not llm_service._backend:
        _log("DeepAudit", "No LLM backend available — generating rule-based ISP plan")
        return _generate_rule_based_plan(simplified, aut_url)

    # Build the simplified data payload for the LLM with explicit valid URLs
    valid_urls = []
    input_pages_data = {}
    for tpl, page in simplified.input_pages.items():
        if page.form_context and page.form_context.field_names:
            url = page.form_context.page_url
            if url:
                valid_urls.append(url)
            input_pages_data[url or tpl] = page.form_context.to_dict()

    if not input_pages_data:
        _log("DeepAudit", "No input pages with form context — skipping ISP generation")
        return []

    # Build constrained prompt with valid URLs listed explicitly
    prompt_payload = {
        "valid_urls": valid_urls,
        "pages": input_pages_data,
    }
    user_prompt = json.dumps(prompt_payload, indent=2, ensure_ascii=False)
    _log("DeepAudit", f"Generating ISP plan for {len(input_pages_data)} input pages via LLM...")

    try:
        raw = llm_service._backend.chat(
            _ISP_SYSTEM_PROMPT,
            user_prompt,
            temperature=0.4,
            max_tokens=8192,
        )
        llm_service._call_count += 1
        _log("DeepAudit", f"LLM response: {len(raw)} chars, starts={raw[:80]!r}")
        # Save raw response for debugging
        try:
            import pathlib
            _dbg = pathlib.Path("results") / "llm_isp_response.txt"
            _dbg.write_text(raw, encoding="utf-8")
        except Exception:
            pass

        # Extract JSON from response
        from core.llm_service import _extract_json
        plan_data = _extract_json(raw)

        # Handle both list and dict formats
        if isinstance(plan_data, dict):
            # Might be wrapped: {"Execution_Queue": [...]}
            if "Execution_Queue" in plan_data:
                plan_data = plan_data["Execution_Queue"]
            elif "execution_queue" in plan_data:
                plan_data = plan_data["execution_queue"]
            else:
                # Try values if it's keyed by page
                all_tests = []
                for v in plan_data.values():
                    if isinstance(v, list):
                        all_tests.extend(v)
                plan_data = all_tests

        if not isinstance(plan_data, list):
            _log("DeepAudit", f"LLM returned unexpected format: {type(plan_data)}")
            return _generate_rule_based_plan(simplified, aut_url)

        tests: List[ISPTestCase] = []
        # Build set of valid URL templates for validation
        valid_url_set = set()
        for url in valid_urls:
            valid_url_set.add(url.rstrip("/"))
            valid_url_set.add(_normalise_url_template(url))
        for item in plan_data:
            if not isinstance(item, dict):
                continue
            page_url = item.get("page_url", "")
            # Resolve relative URLs
            if page_url.startswith("/"):
                page_url = aut_url.rstrip("/") + page_url
            # Validate URL against known pages
            url_norm = page_url.rstrip("/")
            url_tpl = _normalise_url_template(page_url)
            if url_norm not in valid_url_set and url_tpl not in valid_url_set:
                _log("DeepAudit", f"  ⚠ Rejected hallucinated URL: {page_url}")
                continue
            tests.append(ISPTestCase(
                page_url=page_url,
                test_name=item.get("test_name", "unnamed"),
                test_category=item.get("test_category", "unknown"),
                input_values=item.get("input_values", {}),
                expected_behavior=item.get("expected_behavior", "unknown"),
            ))

        _log("DeepAudit", f"LLM generated {len(tests)} valid ISP test cases (rejected {len(plan_data) - len(tests)} hallucinated)")

        # Fill in rule-based tests for pages not covered by LLM
        llm_pages = {_normalise_url_template(t.page_url) for t in tests}
        rule_tests = _generate_rule_based_plan(simplified, aut_url)
        supplemental = [t for t in rule_tests if _normalise_url_template(t.page_url) not in llm_pages]
        if supplemental:
            _log("DeepAudit", f"Adding {len(supplemental)} rule-based tests for {len(set(_normalise_url_template(t.page_url) for t in supplemental))} uncovered pages")
            tests.extend(supplemental)

        # Limit per page
        per_page: Dict[str, int] = defaultdict(int)
        filtered = []
        for t in tests:
            tpl = _normalise_url_template(t.page_url)
            if per_page[tpl] < max_tests_per_page:
                filtered.append(t)
                per_page[tpl] += 1
        if len(filtered) < len(tests):
            _log("DeepAudit", f"Capped to {len(filtered)} tests (max {max_tests_per_page}/page)")
        return filtered

    except Exception as e:
        _log("DeepAudit", f"LLM ISP generation failed: {type(e).__name__}: {str(e)[:300]} — falling back to rule-based")
        return _generate_rule_based_plan(simplified, aut_url)


def generate_sequential_isp_plan(
    simplified: SimplifiedGraph,
    llm_service: "LLMFormService",
    aut_url: str,
) -> List[SequentialISPTestCase]:
    """Phase 2b: Generate multi-step ISP sequences for stateful branch coverage.

    Uses LLM to produce step-by-step test flows where each step sets up state
    for the next (e.g., 'set balance=0, then request leave').
    Falls back to rule-based sequences if LLM unavailable.
    """
    if not llm_service or not llm_service._backend:
        _log("DeepAudit", "No LLM backend — generating rule-based sequential ISP")
        return _generate_rule_based_sequences(simplified, aut_url)

    # Build pages data for the prompt
    valid_urls = []
    input_pages_data = {}
    for tpl, page in simplified.input_pages.items():
        if page.form_context and page.form_context.field_names:
            url = page.form_context.page_url
            if url:
                valid_urls.append(url)
            input_pages_data[url or tpl] = page.form_context.to_dict()

    if len(input_pages_data) < 2:
        _log("DeepAudit", "Need ≥2 input pages for sequential ISP — skipping")
        return _generate_rule_based_sequences(simplified, aut_url)

    prompt_payload = {"valid_urls": valid_urls, "pages": input_pages_data}
    pages_json = json.dumps(prompt_payload, indent=2, ensure_ascii=False)
    user_prompt = _SEQUENTIAL_ISP_PROMPT.format(pages_json=pages_json)

    try:
        raw = llm_service._backend.chat(
            user_prompt,
            "Generate multi-step stateful test sequences.",
            temperature=0.4,
            max_tokens=4096,
        )
        llm_service._call_count += 1
        _log("DeepAudit", f"Sequential ISP response: {len(raw)} chars")

        from core.llm_service import _extract_json
        plan_data = _extract_json(raw)

        if isinstance(plan_data, dict):
            for key in ("sequences", "Execution_Queue", "tests"):
                if key in plan_data:
                    plan_data = plan_data[key]
                    break

        if not isinstance(plan_data, list):
            _log("DeepAudit", f"Sequential ISP: unexpected format {type(plan_data)}")
            return _generate_rule_based_sequences(simplified, aut_url)

        # Build URL validation set
        valid_url_set = set()
        for url in valid_urls:
            valid_url_set.add(url.rstrip("/"))
            valid_url_set.add(_normalise_url_template(url))

        sequences: List[SequentialISPTestCase] = []
        for seq_item in plan_data:
            if not isinstance(seq_item, dict):
                continue
            steps_data = seq_item.get("steps", [])
            if not isinstance(steps_data, list) or len(steps_data) < 2:
                continue

            steps: List[ISPTestCase] = []
            all_valid = True
            for step in steps_data:
                if not isinstance(step, dict):
                    all_valid = False
                    break
                page_url = step.get("page_url", "")
                if page_url.startswith("/"):
                    page_url = aut_url.rstrip("/") + page_url
                url_norm = page_url.rstrip("/")
                if url_norm not in valid_url_set and _normalise_url_template(page_url) not in valid_url_set:
                    all_valid = False
                    break
                steps.append(ISPTestCase(
                    page_url=page_url,
                    test_name=step.get("test_name", "step"),
                    test_category=step.get("test_category", "stateful"),
                    input_values=step.get("input_values", {}),
                    expected_behavior=step.get("expected_behavior", "unknown"),
                ))

            if all_valid and steps:
                sequences.append(SequentialISPTestCase(
                    sequence_name=seq_item.get("sequence_name", "unnamed"),
                    description=seq_item.get("description", ""),
                    steps=steps,
                ))

        _log("DeepAudit", f"LLM generated {len(sequences)} sequential ISP sequences "
             f"({sum(len(s.steps) for s in sequences)} total steps)")
        # Supplement with rule-based if we got fewer than 2
        if len(sequences) < 2:
            rule_seqs = _generate_rule_based_sequences(simplified, aut_url)
            existing_names = {s.sequence_name for s in sequences}
            for rs in rule_seqs:
                if rs.sequence_name not in existing_names:
                    sequences.append(rs)
        return sequences[:8]  # Cap at 8 sequences

    except Exception as e:
        _log("DeepAudit", f"Sequential ISP failed: {type(e).__name__}: {str(e)[:200]} — falling back to rules")
        return _generate_rule_based_sequences(simplified, aut_url)


def _generate_rule_based_sequences(
    simplified: SimplifiedGraph,
    aut_url: str,
) -> List[SequentialISPTestCase]:
    """Generate rule-based sequential test cases from form structure analysis."""
    sequences: List[SequentialISPTestCase] = []
    pages_with_forms = [
        (tpl, page) for tpl, page in simplified.input_pages.items()
        if page.form_context and page.form_context.field_names
    ]
    if len(pages_with_forms) < 1:
        return sequences

    for tpl, page in pages_with_forms:
        fc = page.form_context
        url = fc.page_url or (page.concrete_urls[0] if page.concrete_urls else "")
        if not url:
            continue

        # Sequence 1: Submit, then re-submit (duplicate detection)
        sequences.append(SequentialISPTestCase(
            sequence_name=f"duplicate_submit_{tpl}",
            description="Submit form with valid data, then re-submit same data to test duplicate handling",
            steps=[
                ISPTestCase(
                    page_url=url,
                    test_name=f"first_submit_{tpl}",
                    test_category="stateful",
                    input_values={fn: f"TestValue{i}" for i, fn in enumerate(fc.field_names[:3])},
                    expected_behavior="success",
                ),
                ISPTestCase(
                    page_url=url,
                    test_name=f"duplicate_submit_{tpl}",
                    test_category="duplicate",
                    input_values={fn: f"TestValue{i}" for i, fn in enumerate(fc.field_names[:3])},
                    expected_behavior="validation_error",
                ),
            ],
        ))

        # Sequence 2: Fill partially + submit, then fill fully (incomplete → complete)
        if len(fc.field_names) >= 2:
            sequences.append(SequentialISPTestCase(
                sequence_name=f"partial_then_full_{tpl}",
                description="Submit partially filled form, then submit with all fields to test state recovery",
                steps=[
                    ISPTestCase(
                        page_url=url,
                        test_name=f"partial_{tpl}",
                        test_category="stateful",
                        input_values={fc.field_names[0]: "PartialData"},
                        expected_behavior="validation_error",
                    ),
                    ISPTestCase(
                        page_url=url,
                        test_name=f"full_after_partial_{tpl}",
                        test_category="stateful",
                        input_values={fn: f"FullData{i}" for i, fn in enumerate(fc.field_names)},
                        expected_behavior="success",
                    ),
                ],
            ))

    # Cross-page sequence: if we have ≥2 form pages, test navigation between them
    if len(pages_with_forms) >= 2:
        p1_tpl, p1 = pages_with_forms[0]
        p2_tpl, p2 = pages_with_forms[1]
        fc1 = p1.form_context
        fc2 = p2.form_context
        url1 = fc1.page_url or (p1.concrete_urls[0] if p1.concrete_urls else "")
        url2 = fc2.page_url or (p2.concrete_urls[0] if p2.concrete_urls else "")
        if url1 and url2:
            sequences.append(SequentialISPTestCase(
                sequence_name=f"cross_page_{p1_tpl}_{p2_tpl}",
                description="Submit on page A then test dependent behaviour on page B",
                steps=[
                    ISPTestCase(
                        page_url=url1,
                        test_name=f"setup_{p1_tpl}",
                        test_category="stateful",
                        input_values={fn: f"Setup{i}" for i, fn in enumerate(fc1.field_names[:2])},
                        expected_behavior="success",
                    ),
                    ISPTestCase(
                        page_url=url2,
                        test_name=f"dependent_{p2_tpl}",
                        test_category="stateful",
                        input_values={fn: f"Dependent{i}" for i, fn in enumerate(fc2.field_names[:2])},
                        expected_behavior="success",
                    ),
                ],
            ))

    _log("DeepAudit", f"Rule-based sequential ISP: {len(sequences)} sequences")
    return sequences[:8]


def _generate_rule_based_plan(
    simplified: SimplifiedGraph,
    aut_url: str,
    max_tests_per_page: int = 8,
) -> List[ISPTestCase]:
    """Fallback: generate ISP tests from rules when LLM is unavailable."""
    tests: List[ISPTestCase] = []

    for tpl, page in simplified.input_pages.items():
        fc = page.form_context
        if not fc or not fc.field_names:
            continue

        url = fc.page_url or (page.concrete_urls[0] if page.concrete_urls else "")
        if not url:
            continue

        page_tests: List[ISPTestCase] = []

        # 1. Empty submission (all fields blank)
        page_tests.append(ISPTestCase(
            page_url=url,
            test_name=f"empty_submit_{tpl}",
            test_category="omission",
            input_values={fn: "" for fn in fc.field_names},
            expected_behavior="validation_error",
        ))

        # 2. Boundary: very long strings
        for fn in fc.field_names:
            page_tests.append(ISPTestCase(
                page_url=url,
                test_name=f"long_string_{fn}",
                test_category="boundary",
                input_values={fn: "A" * 500},
                expected_behavior="validation_error",
            ))

        # 3. Type error: non-numeric in numeric fields
        for fn, ft in zip(fc.field_names, fc.field_types):
            if ft in ("number", "date", "datetime-local"):
                page_tests.append(ISPTestCase(
                    page_url=url,
                    test_name=f"type_error_{fn}",
                    test_category="type_error",
                    input_values={fn: "not_a_number_xyz"},
                    expected_behavior="validation_error",
                ))

        # 4. Special characters
        for fn in fc.field_names[:2]:  # limit to first 2 fields
            page_tests.append(ISPTestCase(
                page_url=url,
                test_name=f"special_chars_{fn}",
                test_category="injection",
                input_values={fn: "<script>alert(1)</script>"},
                expected_behavior="validation_error",
            ))

        # 5. Date conflict (if START_DATE and END_DATE both present)
        if any("start" in fn.lower() or "from" in fn.lower() for fn in fc.field_names):
            start_fn = next((fn for fn in fc.field_names if "start" in fn.lower() or "from" in fn.lower()), None)
            end_fn = next((fn for fn in fc.field_names if "end" in fn.lower() or "to" in fn.lower()), None)
            if start_fn and end_fn:
                page_tests.append(ISPTestCase(
                    page_url=url,
                    test_name=f"date_conflict_{start_fn}_{end_fn}",
                    test_category="conflict",
                    input_values={start_fn: "2030-12-31", end_fn: "2020-01-01"},
                    expected_behavior="validation_error",
                ))

        # Cap tests per page
        tests.extend(page_tests[:max_tests_per_page])

    _log("DeepAudit", f"Rule-based ISP generated {len(tests)} test cases")
    return tests


# ---------------------------------------------------------------------------
# Phase 3: Execution layer — replay ISP plans with state resets
# ---------------------------------------------------------------------------

def execute_isp_plan(
    ctx: "AgentContext",
    tests: List[ISPTestCase],
    budget_seconds: int = 1500,  # 25 minutes default
) -> List[ISPTestCase]:
    """Phase 3: Execute ISP test cases with precise navigation and state resets.

    For each test case:
    1. Navigate directly to the target page
    2. Fill form fields with ISP-generated values
    3. Submit and observe result
    4. Record coverage delta
    5. Reset state (page.reload or navigate back)
    """
    from agent_framework.ports import ActionCommand

    if not tests:
        _log("DeepAudit", "No ISP tests to execute")
        return tests

    BATCH_SIZE = 5
    browser = ctx.runtime.browser
    tracker = ctx.runtime.blackbox_coverage_tracker
    start_time = time.time()
    executed = 0
    coverage_gains = 0
    batch_results: List[Dict[str, Any]] = []  # Accumulate for LLM feedback
    # Track URLs that consistently fail — skip remaining tests for them
    skip_url_templates: Set[str] = set()
    _SKIP_RESULTS = {"redirect_no_fields", "no_visible_fields", "no_form_fields"}

    _log("DeepAudit", f"═══ ISP Execution: {len(tests)} tests, budget={budget_seconds}s, batch_size={BATCH_SIZE} ═══")

    for i, tc in enumerate(tests):
        elapsed = time.time() - start_time
        if elapsed > budget_seconds:
            _log("DeepAudit", f"Time budget exhausted after {i}/{len(tests)} tests ({elapsed:.0f}s)")
            break

        # Skip URLs that have already shown persistent failures
        url_tpl = _normalise_url_template(tc.page_url)
        if url_tpl in skip_url_templates:
            tc.actual_result = "skipped_url"
            tc.executed = True
            executed += 1
            continue

        # Snapshot coverage before
        try:
            line_before = tracker.current_line_pct()
            branch_before = tracker.current_branch_pct()
        except Exception:
            line_before = branch_before = 0.0

        try:
            # 1. Navigate to target page
            _log("DeepAudit", f"  [{i+1}/{len(tests)}] {tc.test_category}: {tc.test_name}")
            browser.execute(ActionCommand(
                goal_id="isp_nav",
                action_name="navigate",
                params={"url": tc.page_url},
            ))
            time.sleep(0.5)

            # ── Field Presence Guard ──
            pw_page = getattr(browser, 'page', None)
            if pw_page:
                current_url = pw_page.url or ""
                target_norm = tc.page_url.rstrip("/")
                current_norm = current_url.rstrip("/")
                # Check for redirect (auth wall, 404, etc.)
                if _normalise_url_template(current_norm) != _normalise_url_template(target_norm):
                    live_fields = _scan_live_fields(pw_page)
                    # If redirected to login, try proceeding with whatever page we're on
                    if not live_fields:
                        tc.actual_result = "redirect_no_fields"
                        tc.executed = True
                        executed += 1
                        skip_url_templates.add(url_tpl)
                        _log("DeepAudit", f"    ⚠ Redirected to {current_url} — no fields found, skipping URL")
                        continue
                    else:
                        _log("DeepAudit", f"    ⚠ Redirected to {current_url} — {len(live_fields)} fields found, attempting fill")
                else:
                    live_fields = _scan_live_fields(pw_page)
                    if not live_fields:
                        tc.actual_result = "no_visible_fields"
                        tc.executed = True
                        executed += 1
                        skip_url_templates.add(url_tpl)
                        _log("DeepAudit", f"    ⚠ Page loaded but no visible form fields — skipping URL")
                        continue

            # 2. Observe page state
            state = browser.observe_state()
            page = ctx.perceptor.perceive(state)

            # 3. Fill form fields (semantic resolution)
            filled = _fill_isp_fields(ctx, tc.input_values)
            if not filled:
                tc.actual_result = "no_form_fields"
                tc.executed = True
                executed += 1
                _log("DeepAudit", f"    ⚠ Could not match any ISP fields to live DOM")
                continue

            # 4. Submit the form
            _submit_form(ctx)
            time.sleep(1.0)

            # 5. Observe result
            post_state = browser.observe_state()
            post_page = ctx.perceptor.perceive(post_state)

            # Determine result
            if post_page.has_errors or post_page.error_signals:
                tc.actual_result = "validation_error"
            elif post_page.is_success or post_page.success_signals:
                tc.actual_result = "success"
            elif post_page.url != tc.page_url:
                tc.actual_result = "redirect"
            else:
                tc.actual_result = "no_change"

            # 6. Collect coverage after
            try:
                cov_tracker = ctx.runtime.blackbox_coverage_tracker
                cov_tracker.collect_whitebox_for_state(
                    hashlib.md5(post_page.url.encode()).hexdigest() if post_page.url else "audit"
                )
            except Exception:
                pass

            try:
                line_after = tracker.current_line_pct()
                branch_after = tracker.current_branch_pct()
            except Exception:
                line_after = branch_after = 0.0

            tc.coverage_delta_line = round(line_after - line_before, 4)
            tc.coverage_delta_branch = round(branch_after - branch_before, 4)

            if tc.coverage_delta_line > 0 or tc.coverage_delta_branch > 0:
                coverage_gains += 1
                _log("DeepAudit", f"    ✓ COVERAGE GAIN: Δline={tc.coverage_delta_line:+.2f}% "
                     f"Δbranch={tc.coverage_delta_branch:+.2f}%")
            else:
                _log("DeepAudit", f"    · result={tc.actual_result} (no new coverage)")

            tc.executed = True
            executed += 1

        except Exception as e:
            _log("DeepAudit", f"    ✗ Error: {e}")
            tc.actual_result = f"error: {str(e)[:80]}"
            tc.executed = True
            executed += 1

        # Accumulate batch results for feedback
        batch_results.append({
            "test_name": tc.test_name,
            "page_url": tc.page_url,
            "category": tc.test_category,
            "result": tc.actual_result,
            "coverage_gain": tc.coverage_delta_line > 0 or tc.coverage_delta_branch > 0,
        })

        # ── Batch checkpoint: Adaptive test generation ──
        if len(batch_results) >= BATCH_SIZE and len(batch_results) % BATCH_SIZE == 0:
            elapsed = time.time() - start_time
            remaining_budget = budget_seconds - elapsed
            if remaining_budget > 120:  # Need at least 2 min to generate + execute
                adaptive_tests = _generate_adaptive_tests(ctx, batch_results, remaining_budget)
                if adaptive_tests:
                    _log("DeepAudit", f"  ── Batch feedback: +{len(adaptive_tests)} adaptive tests generated ──")
                    tests.extend(adaptive_tests)

        # 7. State reset — reload page to ensure test independence
        try:
            if hasattr(browser, 'page') and browser.page:
                browser.page.reload(wait_until="networkidle", timeout=5000)
            else:
                browser.execute(ActionCommand(
                    goal_id="isp_reset",
                    action_name="navigate",
                    params={"url": ctx.aut_url},
                ))
            time.sleep(0.3)
        except Exception:
            pass  # Best-effort reset

    total_time = time.time() - start_time
    _log("DeepAudit", f"═══ ISP Complete: {executed}/{len(tests)} executed, "
         f"{coverage_gains} gained coverage, {total_time:.0f}s ═══")
    return tests


def execute_sequential_plan(
    ctx: "AgentContext",
    sequences: List[SequentialISPTestCase],
    budget_seconds: int = 600,
) -> List[SequentialISPTestCase]:
    """Phase 3b: Execute multi-step ISP sequences for stateful branch coverage.

    Each sequence is a chain of ordered steps. Between steps, we do NOT reset
    state (the state change IS the point of the sequence).
    After each complete sequence, we reset to the AUT root.
    """
    from agent_framework.ports import ActionCommand

    if not sequences:
        _log("DeepAudit", "No sequential ISP tests to execute")
        return sequences

    browser = ctx.runtime.browser
    tracker = ctx.runtime.blackbox_coverage_tracker
    start_time = time.time()
    executed_seqs = 0
    coverage_gains = 0

    _log("DeepAudit", f"═══ Sequential ISP Execution: {len(sequences)} sequences, "
         f"budget={budget_seconds}s ═══")

    for si, seq in enumerate(sequences):
        elapsed = time.time() - start_time
        if elapsed > budget_seconds:
            _log("DeepAudit", f"Sequential budget exhausted after {si}/{len(sequences)} sequences")
            break

        _log("DeepAudit", f"  ▶ Sequence [{si+1}/{len(sequences)}]: {seq.sequence_name}")
        _log("DeepAudit", f"    {seq.description}")

        # Snapshot coverage before the entire sequence
        try:
            line_before = tracker.current_line_pct()
            branch_before = tracker.current_branch_pct()
        except Exception:
            line_before = branch_before = 0.0

        seq_success = True
        for step_i, step in enumerate(seq.steps):
            try:
                # Navigate to step's target page
                _log("DeepAudit", f"    Step {step_i+1}/{len(seq.steps)}: {step.test_name} → {step.page_url}")
                browser.execute(ActionCommand(
                    goal_id="seq_nav",
                    action_name="navigate",
                    params={"url": step.page_url},
                ))
                time.sleep(0.5)

                # Check page loaded
                pw_page = getattr(browser, 'page', None)
                if not pw_page:
                    step.actual_result = "no_page"
                    step.executed = True
                    seq_success = False
                    break

                # Scan live fields
                live_fields = _scan_live_fields(pw_page)
                if not live_fields and step.input_values:
                    step.actual_result = "no_visible_fields"
                    step.executed = True
                    _log("DeepAudit", f"      ⚠ No visible fields on page")
                    # For setup steps, continue anyway (might just need navigation)
                    if step_i < len(seq.steps) - 1:
                        continue
                    seq_success = False
                    break

                # Fill fields
                if step.input_values:
                    filled = _fill_isp_fields(ctx, step.input_values)
                    if not filled:
                        step.actual_result = "no_form_fields"
                        step.executed = True
                        _log("DeepAudit", f"      ⚠ Could not match fields")
                        if step_i < len(seq.steps) - 1:
                            continue
                        seq_success = False
                        break

                    # Submit form
                    _submit_form(ctx)
                    time.sleep(1.0)

                # Observe result
                state = browser.observe_state()
                page = ctx.perceptor.perceive(state)

                if page.has_errors or page.error_signals:
                    step.actual_result = "validation_error"
                elif page.is_success or page.success_signals:
                    step.actual_result = "success"
                elif page.url != step.page_url:
                    step.actual_result = "redirect"
                else:
                    step.actual_result = "no_change"

                step.executed = True
                _log("DeepAudit", f"      → {step.actual_result}")

                # Collect coverage
                try:
                    cov_tracker = ctx.runtime.blackbox_coverage_tracker
                    cov_tracker.collect_whitebox_for_state(
                        hashlib.md5((page.url or "seq").encode()).hexdigest()
                    )
                except Exception:
                    pass

                # Don't reset between steps — state carries forward
                time.sleep(0.3)

            except Exception as e:
                _log("DeepAudit", f"      ✗ Step error: {e}")
                step.actual_result = f"error: {str(e)[:80]}"
                step.executed = True
                seq_success = False
                break

        # Snapshot coverage after the entire sequence
        try:
            line_after = tracker.current_line_pct()
            branch_after = tracker.current_branch_pct()
        except Exception:
            line_after = branch_after = 0.0

        seq.coverage_delta_line = round(line_after - line_before, 4)
        seq.coverage_delta_branch = round(branch_after - branch_before, 4)
        seq.executed = True
        seq.actual_result = "completed" if seq_success else "partial"
        executed_seqs += 1

        if seq.coverage_delta_line > 0 or seq.coverage_delta_branch > 0:
            coverage_gains += 1
            _log("DeepAudit", f"    ✓ SEQUENCE COVERAGE GAIN: Δline={seq.coverage_delta_line:+.2f}% "
                 f"Δbranch={seq.coverage_delta_branch:+.2f}%")
        else:
            _log("DeepAudit", f"    · Sequence complete (no new coverage)")

        # Reset to AUT root after each sequence
        try:
            browser.execute(ActionCommand(
                goal_id="seq_reset",
                action_name="navigate",
                params={"url": ctx.aut_url},
            ))
            time.sleep(0.5)
        except Exception:
            pass

    total_time = time.time() - start_time
    _log("DeepAudit", f"═══ Sequential ISP Complete: {executed_seqs}/{len(sequences)} executed, "
         f"{coverage_gains} with coverage gain, {total_time:.0f}s ═══")
    return sequences


def _scan_live_fields(page) -> List[Dict[str, str]]:
    """Scan the live DOM for all visible form fields with semantic info.

    Returns a list of dicts with: selector, tag, type, id, name, label, placeholder, aria_label.
    """
    try:
        fields = page.evaluate("""() => {
            const results = [];
            const inputs = document.querySelectorAll('input, textarea, select');
            for (const el of inputs) {
                if (!el.offsetParent && el.type !== 'hidden') continue;  // not visible
                if (el.type === 'hidden') continue;
                const rect = el.getBoundingClientRect();
                if (rect.width === 0 && rect.height === 0) continue;

                let labelText = '';
                // Try associated <label>
                if (el.id) {
                    const lbl = document.querySelector('label[for="' + el.id + '"]');
                    if (lbl) labelText = lbl.textContent.trim();
                }
                // Try parent <label>
                if (!labelText) {
                    const parentLabel = el.closest('label');
                    if (parentLabel) labelText = parentLabel.textContent.trim();
                }
                // Try aria-label
                const ariaLabel = el.getAttribute('aria-label') || '';
                // Try placeholder
                const placeholder = el.getAttribute('placeholder') || '';

                // Build a unique CSS selector
                let selector = '';
                if (el.id) {
                    selector = '#' + el.id;
                } else if (el.name) {
                    selector = el.tagName.toLowerCase() + '[name="' + el.name + '"]';
                } else {
                    // Fallback: nth-of-type
                    const tag = el.tagName.toLowerCase();
                    const siblings = Array.from(el.parentElement.querySelectorAll(tag));
                    const idx = siblings.indexOf(el);
                    selector = tag + ':nth-of-type(' + (idx + 1) + ')';
                }

                // For selects, get option texts
                let options = [];
                if (el.tagName === 'SELECT') {
                    options = Array.from(el.options).map(o => ({value: o.value, text: o.text.trim()}));
                }

                results.push({
                    selector: selector,
                    tag: el.tagName.toLowerCase(),
                    type: el.type || el.tagName.toLowerCase(),
                    id: el.id || '',
                    name: el.name || '',
                    label: labelText,
                    placeholder: placeholder,
                    aria_label: ariaLabel,
                    options: options,
                });
            }
            return results;
        }""")
        return fields or []
    except Exception:
        return []


def _fill_isp_fields(ctx: "AgentContext", input_values: Dict[str, str]) -> bool:
    """Fill form fields using multi-strategy matching with Playwright semantic locators.

    Strategies (in order):
    1. CSS selector match (exact selector from ISP plan)
    2. ID/name attribute match
    3. Playwright get_by_label / get_by_placeholder
    4. Fuzzy match against live field metadata
    """
    browser = ctx.runtime.browser
    page = getattr(browser, 'page', None)
    if not page:
        return False

    # Scan live fields on the page
    live_fields = _scan_live_fields(page)
    if not live_fields:
        return False

    filled_count = 0
    for field_key, value in input_values.items():
        filled = False

        # Strategy 1: Try field_key as CSS selector directly
        try:
            el = page.query_selector(field_key)
            if el and el.is_visible():
                filled = _fill_element(page, el, field_key, str(value))
        except Exception:
            pass

        # Strategy 2: ID/name derivation from selector-like keys
        if not filled:
            bare = field_key.lstrip('#').split('[')[0].split('\n')[0].strip()
            if bare:
                for variant_sel in [
                    f"#{bare}",
                    f"input[id='{bare}']", f"textarea[id='{bare}']", f"select[id='{bare}']",
                    f"input[name='{bare}']", f"textarea[name='{bare}']", f"select[name='{bare}']",
                ]:
                    try:
                        el = page.query_selector(variant_sel)
                        if el and el.is_visible():
                            filled = _fill_element(page, el, variant_sel, str(value))
                            if filled:
                                break
                    except Exception:
                        continue

        # Strategy 3: Playwright semantic locators (get_by_label, get_by_placeholder)
        if not filled:
            bare = field_key.lstrip('#').replace('_', ' ').replace('-', ' ').strip()
            if bare:
                # Try get_by_label
                try:
                    loc = page.get_by_label(bare, exact=False)
                    if loc.count() > 0 and loc.first.is_visible():
                        tag = loc.first.evaluate("el => el.tagName.toLowerCase()")
                        if tag == "select":
                            _fill_select_locator(page, loc.first, str(value))
                        else:
                            loc.first.fill(str(value))
                        filled = True
                except Exception:
                    pass

                # Try get_by_placeholder
                if not filled:
                    try:
                        loc = page.get_by_placeholder(bare, exact=False)
                        if loc.count() > 0 and loc.first.is_visible():
                            loc.first.fill(str(value))
                            filled = True
                    except Exception:
                        pass

        # Strategy 4: Fuzzy match against live field metadata
        if not filled and live_fields:
            best_match = _fuzzy_match_field(field_key, live_fields)
            if best_match:
                try:
                    el = page.query_selector(best_match["selector"])
                    if el and el.is_visible():
                        filled = _fill_element(page, el, best_match["selector"], str(value))
                except Exception:
                    pass

        # Strategy 5: Type-based fallback (Element-Grounding)
        # If key contains semantic hints like "email", "password", "date", etc.
        # try matching by HTML input type or related attributes.
        if not filled and live_fields:
            filled = _type_based_match(page, field_key, str(value), live_fields)

        # Strategy 6: Composite wildcard locator (Fuzzy Semantic Matching)
        # Build a Playwright locator with multiple CSS selectors using wildcards
        if not filled:
            filled = _composite_wildcard_match(page, field_key, str(value))

        # Strategy 7: LLM-classified field fallback
        # If we have LLM classification for this field, use its fill_value
        # and try all visible fields of matching type
        if not filled and live_fields:
            filled = _llm_classified_fill(page, field_key, str(value), live_fields)

        if filled:
            filled_count += 1

    return filled_count > 0


def _fill_element(page, el, selector: str, value: str) -> bool:
    """Fill a single element, handling input/textarea/select."""
    try:
        tag = el.evaluate("el => el.tagName.toLowerCase()")
        if tag == "select":
            options = el.evaluate("el => Array.from(el.options).map(o => o.value)")
            if options and len(options) > 1:
                if str(value) in options:
                    page.select_option(selector, value=str(value))
                else:
                    page.select_option(selector, value=options[-1])
        else:
            el.fill("")
            el.fill(str(value))
        return True
    except Exception:
        return False


def _fill_select_locator(page, locator, value: str) -> None:
    """Fill a select element via Locator API."""
    try:
        options = locator.evaluate("el => Array.from(el.options).map(o => o.value)")
        if options and len(options) > 1:
            sel_val = value if value in options else options[-1]
            locator.select_option(value=sel_val)
    except Exception:
        pass


def _fuzzy_match_field(target: str, live_fields: List[Dict[str, str]]) -> Optional[Dict[str, str]]:
    """Find the best matching live field for a given target key.

    Matching priority: id match > name match > label contains > placeholder contains.
    """
    target_lower = target.lstrip('#').replace('_', ' ').replace('-', ' ').lower().strip()
    bare_target = target.lstrip('#').split('[')[0].split('\n')[0].strip().lower()

    best = None
    best_score = 0

    for lf in live_fields:
        score = 0
        # Exact id match
        if lf.get("id", "").lower() == bare_target:
            score = 100
        # Exact name match
        elif lf.get("name", "").lower() == bare_target:
            score = 90
        # Selector match
        elif lf.get("selector", "").lower() == target.lower():
            score = 95
        # Label contains target
        elif target_lower and target_lower in lf.get("label", "").lower():
            score = 70
        # Placeholder contains target
        elif target_lower and target_lower in lf.get("placeholder", "").lower():
            score = 60
        # Aria-label contains target
        elif target_lower and target_lower in lf.get("aria_label", "").lower():
            score = 55
        # Partial id/name match
        elif bare_target and bare_target in lf.get("id", "").lower():
            score = 40
        elif bare_target and bare_target in lf.get("name", "").lower():
            score = 35

        if score > best_score:
            best_score = score
            best = lf

    return best if best_score >= 35 else None


# --- Element-Grounding: Type-based and composite fallback ---

# Map semantic keywords to HTML input types and attribute patterns
_TYPE_HINTS = {
    "email":    {"types": ["email"], "attrs": ["email"]},
    "password": {"types": ["password"], "attrs": ["password", "pass", "pwd"]},
    "date":     {"types": ["date", "datetime-local"], "attrs": ["date"]},
    "phone":    {"types": ["tel"], "attrs": ["phone", "tel", "mobile"]},
    "number":   {"types": ["number"], "attrs": ["amount", "quantity", "num", "count"]},
    "url":      {"types": ["url"], "attrs": ["url", "website", "link"]},
    "name":     {"types": [], "attrs": ["name", "firstname", "lastname", "first_name", "last_name"]},
    "search":   {"types": ["search"], "attrs": ["search", "query", "filter"]},
}


def _type_based_match(
    page, field_key: str, value: str, live_fields: List[Dict[str, str]]
) -> bool:
    """Strategy 5: Match by HTML input type when semantic key contains type hints.

    If field_key contains 'email', look for type="email" or id/name containing 'email'.
    This handles cases where the ISP plan uses a semantically correct but structurally
    wrong selector (e.g., #email_inp doesn't exist but input[type="email"] does).
    """
    key_lower = field_key.lstrip('#').replace('_', ' ').replace('-', ' ').lower()

    for hint_keyword, hint_info in _TYPE_HINTS.items():
        if hint_keyword not in key_lower:
            continue

        # Try matching by HTML type first
        for lf in live_fields:
            lf_type = lf.get("type", "").lower()
            if lf_type in hint_info["types"]:
                try:
                    el = page.query_selector(lf["selector"])
                    if el and el.is_visible():
                        return _fill_element(page, el, lf["selector"], value)
                except Exception:
                    continue

        # Try matching by attribute patterns
        for lf in live_fields:
            lf_id = lf.get("id", "").lower()
            lf_name = lf.get("name", "").lower()
            for attr_pat in hint_info["attrs"]:
                if attr_pat in lf_id or attr_pat in lf_name:
                    try:
                        el = page.query_selector(lf["selector"])
                        if el and el.is_visible():
                            return _fill_element(page, el, lf["selector"], value)
                    except Exception:
                        continue

    return False


def _composite_wildcard_match(page, field_key: str, value: str) -> bool:
    """Strategy 6: Composite Playwright locator with CSS wildcard selectors.

    Builds a union locator: [id*='keyword'], [name*='keyword'], [placeholder*='keyword']
    and tries to fill the first visible match.
    """
    # Extract the most meaningful keyword from the field key
    bare = field_key.lstrip('#').replace('_', ' ').replace('-', ' ').strip()
    # Use the longest single word as keyword (skip very short ones)
    words = [w for w in bare.split() if len(w) >= 3]
    if not words:
        return False

    keyword = max(words, key=len).lower()
    # Safety: don't use overly generic keywords
    if keyword in ("the", "for", "and", "input", "field", "form", "text", "type"):
        return False

    # Build composite CSS selector
    selectors = [
        f"input[id*='{keyword}']",
        f"textarea[id*='{keyword}']",
        f"select[id*='{keyword}']",
        f"input[name*='{keyword}']",
        f"textarea[name*='{keyword}']",
        f"select[name*='{keyword}']",
        f"input[placeholder*='{keyword}' i]",
        f"textarea[placeholder*='{keyword}' i]",
    ]

    for sel in selectors:
        try:
            el = page.query_selector(sel)
            if el and el.is_visible():
                return _fill_element(page, el, sel, value)
        except Exception:
            continue

    return False


def _llm_classified_fill(
    page, field_key: str, value: str, live_fields: List[Dict[str, str]]
) -> bool:
    """Strategy 7: Use LLM-classified field info to match and fill.

    Checks if the LLM field classifier has a cached classification for
    this field_key, then tries to find a matching live DOM field by
    semantic role or type similarity.
    """
    classifier = get_llm_field_classifier()
    # Extract bare name and type for cache lookup
    bare = field_key.lstrip('#').split('[')[0].split('\n')[0].strip()
    # Check cache with empty type (will match any type)
    cached = classifier.get_cached(bare, "")
    if not cached:
        # Try with full key
        cached = classifier.get_cached(field_key, "")
    if not cached:
        return False

    # Use the value from ISP plan, or fall back to LLM fill_value
    fill_val = value if value else cached.fill_value
    if not fill_val:
        return False

    # Try matching by: unmatched visible fields (any field not yet filled)
    # Prefer fields whose id/name/label matches the semantic_role keywords
    role_lower = cached.semantic_role.lower().replace('_', ' ')
    role_words = [w for w in role_lower.split() if len(w) >= 3]

    for lf in live_fields:
        lf_combined = f"{lf.get('id', '')} {lf.get('name', '')} {lf.get('label', '')} {lf.get('placeholder', '')}".lower()
        match = any(w in lf_combined for w in role_words) if role_words else False
        if match:
            try:
                el = page.query_selector(lf["selector"])
                if el and el.is_visible():
                    return _fill_element(page, el, lf["selector"], fill_val)
            except Exception:
                continue

    return False


def _submit_form(ctx: "AgentContext") -> None:
    """Find and click a submit button."""
    from agent_framework.ports import ActionCommand

    page = getattr(ctx.runtime.browser, 'page', None)
    if not page:
        return

    submit_selectors = [
        "button[type='submit']",
        "input[type='submit']",
        "button.btn-success",
        "button.btn-primary",
        "#submit_login",
        "button:has-text('Save')",
        "button:has-text('Submit')",
        "button:has-text('Create')",
        "button:has-text('Add')",
        "button:has-text('Update')",
    ]
    for sel in submit_selectors:
        try:
            el = page.query_selector(sel)
            if el and el.is_visible():
                el.click()
                return
        except Exception:
            continue

    # Fallback: press Enter on the last focused input
    try:
        page.keyboard.press("Enter")
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Adaptive test generation (Proposal C: Step-by-Step Verification)
# ---------------------------------------------------------------------------

_ADAPTIVE_PROMPT = """You are a QA automation expert. Based on the batch results below, generate additional targeted tests.

## Batch results so far:
{batch_summary}

## Available pages and fields:
{pages_info}

RULES:
1. Only use page_url values from the available pages list.
2. Only use field selectors exactly as listed.
3. Focus on:
   - Pages/fields that haven't been tested yet
   - Different input categories for pages where previous tests all had the same result
   - If you see "redirect_no_fields" or "no_visible_fields", SKIP that page
   - If you see "validation_error", try boundary values and type errors for the same fields
   - If you see "success", try injection and permission tests
4. Generate 3-5 new tests.
5. All values in input_values MUST be plain JSON strings. Do NOT use JavaScript such as "a".repeat(N).

Output ONLY a JSON array of test objects with: page_url, test_name, test_category, input_values, expected_behavior."""


def _generate_adaptive_tests(
    ctx: "AgentContext",
    batch_results: List[Dict[str, Any]],
    remaining_budget: float,
) -> List[ISPTestCase]:
    """Generate adaptive ISP tests based on batch execution results."""
    llm_svc = getattr(ctx, '_llm_service', None)
    if not llm_svc or not llm_svc._backend:
        return []

    # Don't generate if running low on budget
    if remaining_budget < 120:
        return []

    # Get the simplified graph for valid pages/fields
    dam = getattr(ctx, '_deep_audit_manager', None)
    if not dam or not dam.simplified:
        return []

    # Build pages info
    pages_info = {}
    valid_urls = []
    for tpl, page in dam.simplified.input_pages.items():
        if page.form_context:
            url = page.form_context.page_url
            if url:
                valid_urls.append(url)
            pages_info[url or tpl] = page.form_context.to_dict()

    if not pages_info:
        return []

    # Build batch summary
    batch_summary = json.dumps(batch_results[-10:], indent=2, ensure_ascii=False)  # Last 10 results
    prompt_data = json.dumps({"valid_urls": valid_urls, "pages": pages_info}, indent=2, ensure_ascii=False)

    prompt = _ADAPTIVE_PROMPT.format(
        batch_summary=batch_summary,
        pages_info=prompt_data,
    )

    try:
        raw = llm_svc._backend.chat(
            prompt,
            "Generate adaptive tests based on the batch results above.",
            temperature=0.5,
            max_tokens=2048,
        )
        llm_svc._call_count += 1

        from core.llm_service import _extract_json
        plan_data = _extract_json(raw)

        if isinstance(plan_data, dict):
            for key in ("Execution_Queue", "execution_queue", "tests"):
                if key in plan_data:
                    plan_data = plan_data[key]
                    break
            else:
                all_tests = []
                for v in plan_data.values():
                    if isinstance(v, list):
                        all_tests.extend(v)
                plan_data = all_tests

        if not isinstance(plan_data, list):
            return []

        # Validate URLs
        valid_url_set = set()
        for url in valid_urls:
            valid_url_set.add(url.rstrip("/"))
            valid_url_set.add(_normalise_url_template(url))

        adaptive_tests = []
        for item in plan_data:
            if not isinstance(item, dict):
                continue
            page_url = item.get("page_url", "")
            if page_url.startswith("/"):
                page_url = ctx.aut_url.rstrip("/") + page_url
            url_norm = page_url.rstrip("/")
            if url_norm not in valid_url_set and _normalise_url_template(page_url) not in valid_url_set:
                continue
            adaptive_tests.append(ISPTestCase(
                page_url=page_url,
                test_name=item.get("test_name", "adaptive"),
                test_category=item.get("test_category", "unknown"),
                input_values=item.get("input_values", {}),
                expected_behavior=item.get("expected_behavior", "unknown"),
            ))

        return adaptive_tests[:5]  # Cap at 5

    except Exception as e:
        _log("DeepAudit", f"  Adaptive generation failed: {e}")
        return []


# ---------------------------------------------------------------------------
# Phase 4: Audit report generation
# ---------------------------------------------------------------------------

@dataclass
class AuditReport:
    """Final output of the DeepAudit process."""
    timestamp: str = ""
    aut_name: str = ""
    aut_url: str = ""
    # Phase 1
    graph_original_states: int = 0
    graph_simplified_states: int = 0
    input_pages_count: int = 0
    # Phase 2 (single-page ISP)
    isp_tests_planned: int = 0
    isp_tests_by_category: Dict[str, int] = field(default_factory=dict)
    # Phase 2b (sequential ISP)
    sequential_tests_planned: int = 0
    # Phase 3 (single-page execution)
    isp_tests_executed: int = 0
    isp_tests_with_coverage_gain: int = 0
    total_line_delta: float = 0.0
    total_branch_delta: float = 0.0
    # Phase 3b (sequential execution)
    sequential_tests_executed: int = 0
    sequential_tests_with_gain: int = 0
    # Coverage comparison
    coverage_before_audit: Dict[str, float] = field(default_factory=dict)
    coverage_after_audit: Dict[str, float] = field(default_factory=dict)
    # Detailed results
    test_results: List[Dict[str, Any]] = field(default_factory=list)
    sequential_results: List[Dict[str, Any]] = field(default_factory=list)
    # Uncoverable analysis
    uncoverable_paths: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "timestamp": self.timestamp,
            "aut_name": self.aut_name,
            "aut_url": self.aut_url,
            "phase_1_abstraction": {
                "graph_original_states": self.graph_original_states,
                "graph_simplified_states": self.graph_simplified_states,
                "input_pages_count": self.input_pages_count,
            },
            "phase_2_isp_plan": {
                "tests_planned": self.isp_tests_planned,
                "by_category": self.isp_tests_by_category,
            },
            "phase_3_execution": {
                "tests_executed": self.isp_tests_executed,
                "tests_with_coverage_gain": self.isp_tests_with_coverage_gain,
                "total_line_delta": round(self.total_line_delta, 2),
                "total_branch_delta": round(self.total_branch_delta, 2),
            },
            "coverage_comparison": {
                "before": self.coverage_before_audit,
                "after": self.coverage_after_audit,
            },
            "test_results": self.test_results,
            "uncoverable_paths_hint": self.uncoverable_paths,
        }
        if self.sequential_results:
            d["phase_2b_sequential_plan"] = {
                "sequences_planned": self.sequential_tests_planned,
            }
            d["phase_3b_sequential_execution"] = {
                "sequences_executed": self.sequential_tests_executed,
                "sequences_with_coverage_gain": self.sequential_tests_with_gain,
            }
            d["sequential_results"] = self.sequential_results
        return d

    def save(self, path: str) -> None:
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, indent=2, ensure_ascii=False)
        _log("DeepAudit", f"Audit report saved to {path}")


# ---------------------------------------------------------------------------
# DeepAuditManager — the orchestrating class
# ---------------------------------------------------------------------------

class DeepAuditManager:
    """Orchestrates the enhanced 6-phase deep audit process.

    Phase 1:   Graph simplification & form context extraction
    Phase 1.5: Live DOM enrichment (Mutation-Aware ISP)
    Phase 2:   LLM ISP test plan generation (single-page)
    Phase 2b:  Sequential ISP plan generation (multi-step stateful)
    Phase 3:   ISP execution (single-page branch blasting)
    Phase 3b:  Sequential ISP execution (stateful branch blasting)
    Phase 4:   Audit report generation

    Usage:
        dam = DeepAuditManager(ctx)
        report = dam.run(budget_seconds=1800)
    """

    def __init__(self, ctx: "AgentContext") -> None:
        self.ctx = ctx
        self.simplified: Optional[SimplifiedGraph] = None
        self.isp_tests: List[ISPTestCase] = []
        self.seq_tests: List[SequentialISPTestCase] = []
        self.report: Optional[AuditReport] = None

    def run(self, budget_seconds: int = 1800) -> AuditReport:
        """Run the full 6-phase deep audit.

        Args:
            budget_seconds: Total time budget for audit (default 30 min).
        """
        start = time.time()

        # Clear per-run LLM classification cache
        clear_llm_field_classifier()

        _log("DeepAudit", "=" * 60)
        _log("DeepAudit", "  DeepAuditManager — 6-Phase Branch Blaster")
        _log("DeepAudit", f"  AUT: {self.ctx.aut_name}  Budget: {budget_seconds}s")
        _log("DeepAudit", f"  Features: Mutation-Aware + Sequential + Element-Grounding")
        _log("DeepAudit", "=" * 60)

        report = AuditReport(
            timestamp=time.strftime("%Y-%m-%d %H:%M:%S"),
            aut_name=self.ctx.aut_name,
            aut_url=self.ctx.aut_url,
        )

        # Snapshot coverage before audit
        try:
            tracker = self.ctx.runtime.blackbox_coverage_tracker
            report.coverage_before_audit = {
                "line": round(tracker.current_line_pct(), 2),
                "branch": round(tracker.current_branch_pct(), 2),
            }
        except Exception:
            report.coverage_before_audit = {"line": 0, "branch": 0}

        # --- Phase 1: Abstraction ---
        _log("DeepAudit", "── Phase 1: Asset Simplification & Graph Abstraction ──")
        phase1_start = time.time()

        self.simplified = simplify_web_graph(
            self.ctx.runtime.site_map,
            self.ctx.aut_url,
        )
        self.simplified = extract_form_context(
            self.ctx.runtime.site_map,
            self.ctx._interaction_tree,
            self.simplified,
            self.ctx.aut_url,
            llm_service=getattr(self.ctx, '_llm_service', None),
        )

        report.graph_original_states = self.simplified.total_states_original
        report.graph_simplified_states = self.simplified.total_states_simplified
        report.input_pages_count = len(self.simplified.input_pages)
        phase1_time = time.time() - phase1_start
        _log("DeepAudit", f"Phase 1 complete in {phase1_time:.1f}s")

        # --- Phase 1.5: Live DOM Enrichment (Mutation-Aware) ---
        _log("DeepAudit", "── Phase 1.5: Live DOM Enrichment (Grey-Box Upgrade) ──")
        phase15_start = time.time()
        enrich_budget = min(90, max(30, int(budget_seconds * 0.05)))  # ~5% of budget
        try:
            self.simplified = enrich_form_context_live(
                self.ctx, self.simplified, budget_seconds=enrich_budget
            )
            # Log enrichment stats
            pages_with_options = sum(
                1 for p in self.simplified.input_pages.values()
                if p.form_context and p.form_context.select_options
            )
            pages_with_values = sum(
                1 for p in self.simplified.input_pages.values()
                if p.form_context and p.form_context.existing_values
            )
            _log("DeepAudit", f"Phase 1.5 complete in {time.time()-phase15_start:.1f}s — "
                 f"{pages_with_options} pages with select options, "
                 f"{pages_with_values} pages with existing values")
        except Exception as e:
            _log("DeepAudit", f"Phase 1.5 failed (non-fatal): {e}")

        # --- Phase 2: ISP Plan Generation ---
        _log("DeepAudit", "── Phase 2: ISP Test Plan Generation (Mutation-Aware) ──")
        phase2_start = time.time()

        llm_svc = getattr(self.ctx, '_llm_service', None)
        self.isp_tests = generate_isp_plan(
            self.simplified,
            llm_svc,
            self.ctx.aut_url,
        )

        report.isp_tests_planned = len(self.isp_tests)
        cat_counts: Dict[str, int] = defaultdict(int)
        for t in self.isp_tests:
            cat_counts[t.test_category] += 1
        report.isp_tests_by_category = dict(cat_counts)
        phase2_time = time.time() - phase2_start
        _log("DeepAudit", f"Phase 2 complete in {phase2_time:.1f}s — {len(self.isp_tests)} tests planned")

        # --- Phase 2b: Sequential ISP Plan Generation ---
        _log("DeepAudit", "── Phase 2b: Sequential ISP Plan Generation (Stateful) ──")
        phase2b_start = time.time()
        try:
            self.seq_tests = generate_sequential_isp_plan(
                self.simplified,
                llm_svc,
                self.ctx.aut_url,
            )
        except Exception as e:
            _log("DeepAudit", f"Phase 2b failed (non-fatal): {e}")
            self.seq_tests = []
        phase2b_time = time.time() - phase2b_start
        total_seq_steps = sum(len(s.steps) for s in self.seq_tests)
        _log("DeepAudit", f"Phase 2b complete in {phase2b_time:.1f}s — "
             f"{len(self.seq_tests)} sequences ({total_seq_steps} steps)")

        # --- Phase 3: ISP Execution (Single-Page) ---
        _log("DeepAudit", "── Phase 3: ISP Execution (Branch Blasting + Element-Grounding) ──")
        self.ctx._deep_audit_manager = self
        remaining = budget_seconds - int(time.time() - start)
        # Allocate: 60% for single-page, 30% for sequential, 10% for report
        phase3_budget = max(60, int(remaining * 0.6))
        self.isp_tests = execute_isp_plan(
            self.ctx,
            self.isp_tests,
            budget_seconds=phase3_budget,
        )

        executed = [t for t in self.isp_tests if t.executed]
        gained = [t for t in executed if t.coverage_delta_line > 0 or t.coverage_delta_branch > 0]
        report.isp_tests_executed = len(executed)
        report.isp_tests_with_coverage_gain = len(gained)
        report.total_line_delta = sum(t.coverage_delta_line for t in executed)
        report.total_branch_delta = sum(t.coverage_delta_branch for t in executed)
        report.test_results = [t.to_dict() for t in self.isp_tests]

        # --- Phase 3b: Sequential ISP Execution ---
        if self.seq_tests:
            _log("DeepAudit", "── Phase 3b: Sequential ISP Execution (Stateful Blasting) ──")
            remaining = budget_seconds - int(time.time() - start)
            phase3b_budget = max(60, int(remaining * 0.75))  # 75% of what's left
            self.seq_tests = execute_sequential_plan(
                self.ctx,
                self.seq_tests,
                budget_seconds=phase3b_budget,
            )

            seq_executed = [s for s in self.seq_tests if s.executed]
            seq_gained = [s for s in seq_executed if s.coverage_delta_line > 0 or s.coverage_delta_branch > 0]
            report.sequential_tests_executed = len(seq_executed)
            report.sequential_tests_with_gain = len(seq_gained)
            report.total_line_delta += sum(s.coverage_delta_line for s in seq_executed)
            report.total_branch_delta += sum(s.coverage_delta_branch for s in seq_executed)
            report.sequential_results = [s.to_dict() for s in self.seq_tests]

        # --- Phase 4: Report ---
        _log("DeepAudit", "── Phase 4: Audit Report Generation ──")

        # Snapshot coverage after audit
        try:
            tracker = self.ctx.runtime.blackbox_coverage_tracker
            report.coverage_after_audit = {
                "line": round(tracker.current_line_pct(), 2),
                "branch": round(tracker.current_branch_pct(), 2),
            }
        except Exception:
            report.coverage_after_audit = {"line": 0, "branch": 0}

        # Analyse uncoverable paths
        report.uncoverable_paths = self._analyse_uncoverable()

        total = time.time() - start
        _log("DeepAudit", "=" * 60)
        _log("DeepAudit", f"  AUDIT COMPLETE in {total:.0f}s")
        _log("DeepAudit",
             f"  Before: line={report.coverage_before_audit.get('line', 0):.2f}% "
             f"branch={report.coverage_before_audit.get('branch', 0):.2f}%")
        _log("DeepAudit",
             f"  After:  line={report.coverage_after_audit.get('line', 0):.2f}% "
             f"branch={report.coverage_after_audit.get('branch', 0):.2f}%")
        _log("DeepAudit",
             f"  Delta:  Δline={report.total_line_delta:+.2f}% "
             f"Δbranch={report.total_branch_delta:+.2f}%")
        _log("DeepAudit",
             f"  Tests: {report.isp_tests_executed}/{report.isp_tests_planned} single-page executed, "
             f"{report.isp_tests_with_coverage_gain} with new coverage")
        if self.seq_tests:
            _log("DeepAudit",
                 f"  Sequences: {report.sequential_tests_executed}/{len(self.seq_tests)} executed, "
                 f"{report.sequential_tests_with_gain} with new coverage")
        _log("DeepAudit", "=" * 60)

        self.report = report

        # Save to results dir
        if self.ctx.results_dir:
            report_path = os.path.join(self.ctx.results_dir, "logs", "audit_report.json")
            report.save(report_path)

        # Also save the simplified graph for reference
        if self.ctx.results_dir:
            sg_path = os.path.join(self.ctx.results_dir, "logs", "simplified_graph.json")
            try:
                with open(sg_path, "w", encoding="utf-8") as f:
                    json.dump(self.simplified.to_dict(), f, indent=2, ensure_ascii=False)
            except Exception:
                pass

        return report

    def _analyse_uncoverable(self) -> List[str]:
        """Heuristic analysis of potentially uncoverable paths."""
        hints = []
        # Check for pages that gained zero coverage across all tests
        uncovered_pages: Set[str] = set()
        for t in self.isp_tests:
            if t.executed and t.coverage_delta_line == 0 and t.coverage_delta_branch == 0:
                tpl = _normalise_url_template(t.page_url)
                uncovered_pages.add(tpl)

        # Remove pages that did gain coverage in at least one test
        for t in self.isp_tests:
            if t.executed and (t.coverage_delta_line > 0 or t.coverage_delta_branch > 0):
                tpl = _normalise_url_template(t.page_url)
                uncovered_pages.discard(tpl)

        if uncovered_pages:
            hints.append(
                f"{len(uncovered_pages)} page template(s) showed zero coverage gain across all ISP tests: "
                + ", ".join(sorted(uncovered_pages)[:10])
            )
            hints.append(
                "These may contain: server-side error handlers (500/404), "
                "email-triggered flows, cron-job paths, or admin-only middleware "
                "that cannot be reached through the browser."
            )

        return hints
