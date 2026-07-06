"""Unit tests for core.deep_audit — DeepAuditManager Phase 1-4."""

import json
import os
import sys
import pytest
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any
from unittest.mock import MagicMock, patch

# Ensure project root on path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from core.deep_audit import (
    DeepAuditManager,
    SimplifiedGraph,
    SimplifiedPage,
    FormContext,
    ISPTestCase,
    SequentialISPTestCase,
    AuditReport,
    _normalise_url_template,
    simplify_web_graph,
    extract_form_context,
    generate_isp_plan,
    generate_sequential_isp_plan,
    _generate_rule_based_plan,
    _generate_rule_based_sequences,
    _fuzzy_match_field,
    _type_based_match,
    _composite_wildcard_match,
)
from core.llm_field_classifier import (
    LLMFieldClassifier,
    FieldClassification,
    PageClassification,
    get_llm_field_classifier,
    clear_llm_field_classifier,
)
from agent_framework.core import (
    DirectedGraph,
    InteractiveElement,
    NavigationEdge,
    StateNode,
)
from agent_framework.interaction_tree import InteractionTree


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _make_state(ui_hash: str, url: str, elements: List[InteractiveElement] = None) -> StateNode:
    return StateNode(
        ui_hash=ui_hash,
        url=url,
        elements=elements or [],
    )


def _build_test_graph() -> DirectedGraph:
    """Build a small DirectedGraph with 6 states, 2 of which have forms."""
    g = DirectedGraph()
    states = [
        _make_state("h_root", "http://localhost:3000/"),
        _make_state("h_login", "http://localhost:3000/login", [
            InteractiveElement(selector="#email", tag="input", text="Email"),
            InteractiveElement(selector="#pass", tag="input", text="Password"),
            InteractiveElement(selector="#btn", tag="button", text="Login"),
        ]),
        _make_state("h_dash", "http://localhost:3000/dashboard"),
        _make_state("h_user1", "http://localhost:3000/users/edit/1/"),
        _make_state("h_user2", "http://localhost:3000/users/edit/2/"),
        _make_state("h_create", "http://localhost:3000/users/create", [
            InteractiveElement(selector="#name", tag="input", text="Name"),
            InteractiveElement(selector="#email", tag="input", text="Email"),
            InteractiveElement(selector="#dept", tag="select", text="Department"),
            InteractiveElement(selector="#save", tag="button", text="Save"),
        ]),
        # Foreign AUT state (should be filtered)
        _make_state("h_foreign", "http://localhost:9999/other-app"),
    ]
    for s in states:
        g.add_state(s)
    # Edges
    g.add_transition("h_root", "h_login", NavigationEdge(action_type="click", target_locator="#login-link"))
    g.add_transition("h_login", "h_dash", NavigationEdge(action_type="submit", target_locator="#btn"))
    g.add_transition("h_dash", "h_user1", NavigationEdge(action_type="click", target_locator="#u1"))
    g.add_transition("h_dash", "h_user2", NavigationEdge(action_type="click", target_locator="#u2"))
    g.add_transition("h_dash", "h_create", NavigationEdge(action_type="click", target_locator="#create"))
    return g


# ---------------------------------------------------------------------------
# Phase 1: URL normalisation
# ---------------------------------------------------------------------------

class TestURLNormalisation:
    def test_numeric_id_collapsed(self):
        assert _normalise_url_template("http://localhost:3000/users/edit/42/") == \
               "http://localhost:3000/users/edit/{id}"

    def test_multiple_ids(self):
        t = _normalise_url_template("http://localhost:3000/org/5/users/99/edit")
        assert "{id}" in t
        assert "5" not in t
        assert "99" not in t

    def test_query_string_stripped(self):
        assert "?" not in _normalise_url_template("http://localhost:3000/page?foo=1&bar=2")

    def test_fragment_stripped(self):
        assert "#" not in _normalise_url_template("http://localhost:3000/page#section")

    def test_trailing_slash_stripped(self):
        result = _normalise_url_template("http://localhost:3000/dashboard/")
        assert not result.endswith("/")


# ---------------------------------------------------------------------------
# Phase 1: simplify_web_graph
# ---------------------------------------------------------------------------

class TestSimplifyWebGraph:
    def test_basic_simplification(self):
        g = _build_test_graph()
        sg = simplify_web_graph(g, "http://localhost:3000")

        # 7 states → fewer templates (users/edit/1 and users/edit/2 merge)
        assert sg.total_states_original == 7
        assert sg.total_states_simplified < sg.total_states_original

    def test_foreign_states_filtered(self):
        g = _build_test_graph()
        sg = simplify_web_graph(g, "http://localhost:3000")

        for tpl in sg.pages:
            assert "9999" not in tpl

    def test_input_pages_detected(self):
        g = _build_test_graph()
        sg = simplify_web_graph(g, "http://localhost:3000")

        # At least login + create forms should be detected
        assert len(sg.input_pages) >= 2

    def test_url_merging(self):
        g = _build_test_graph()
        sg = simplify_web_graph(g, "http://localhost:3000")

        # users/edit/1 and users/edit/2 → one template
        user_tpls = [t for t in sg.pages if "users/edit" in t]
        assert len(user_tpls) == 1
        # that merged template should have 2 concrete URLs
        assert len(sg.pages[user_tpls[0]].concrete_urls) == 2

    def test_hash_router_form_pages_are_not_merged_into_root(self):
        g = DirectedGraph()
        first = StateNode(ui_hash="h1", url="http://localhost:3201/#/admin/user-edit")
        first.elements = [InteractiveElement(selector="#name", tag="input", text="Name", element_type="input")]
        second = StateNode(ui_hash="h2", url="http://localhost:3201/#/admin/invitation-edit")
        second.elements = [InteractiveElement(selector="#email", tag="input", text="Email", element_type="input")]
        g.add_state(first)
        g.add_state(second)

        sg = simplify_web_graph(g, "http://localhost:3201")

        assert len(sg.input_pages) == 2
        assert any("#/admin/user-edit" in tpl for tpl in sg.input_pages)
        assert any("#/admin/invitation-edit" in tpl for tpl in sg.input_pages)


# ---------------------------------------------------------------------------
# Phase 1: extract_form_context
# ---------------------------------------------------------------------------

class TestExtractFormContext:
    def test_enrichment(self):
        g = _build_test_graph()
        sg = simplify_web_graph(g, "http://localhost:3000")
        itree = InteractionTree()
        sg = extract_form_context(g, itree, sg, "http://localhost:3000")

        enriched = sum(1 for p in sg.input_pages.values() if p.form_context)
        assert enriched > 0

    def test_field_extraction(self):
        g = _build_test_graph()
        sg = simplify_web_graph(g, "http://localhost:3000")
        itree = InteractionTree()
        sg = extract_form_context(g, itree, sg, "http://localhost:3000")

        # Find the create page
        create_page = None
        for tpl, page in sg.input_pages.items():
            if "create" in tpl:
                create_page = page
                break

        assert create_page is not None
        fc = create_page.form_context
        assert fc is not None
        # Should have 3 input fields (name, email, dept — not the button)
        assert len(fc.field_names) == 3


# ---------------------------------------------------------------------------
# Phase 2: Rule-based ISP plan generation
# ---------------------------------------------------------------------------

class TestRuleBasedPlan:
    def test_generates_tests(self):
        g = _build_test_graph()
        sg = simplify_web_graph(g, "http://localhost:3000")
        itree = InteractionTree()
        sg = extract_form_context(g, itree, sg, "http://localhost:3000")

        tests = _generate_rule_based_plan(sg, "http://localhost:3000")
        assert len(tests) > 0

    def test_categories_present(self):
        g = _build_test_graph()
        sg = simplify_web_graph(g, "http://localhost:3000")
        itree = InteractionTree()
        sg = extract_form_context(g, itree, sg, "http://localhost:3000")

        tests = _generate_rule_based_plan(sg, "http://localhost:3000")
        categories = {t.test_category for t in tests}
        # At least omission and boundary should be present
        assert "omission" in categories
        assert "boundary" in categories

    def test_empty_submit_included(self):
        g = _build_test_graph()
        sg = simplify_web_graph(g, "http://localhost:3000")
        itree = InteractionTree()
        sg = extract_form_context(g, itree, sg, "http://localhost:3000")

        tests = _generate_rule_based_plan(sg, "http://localhost:3000")
        empty_tests = [t for t in tests if "empty_submit" in t.test_name]
        assert len(empty_tests) > 0


# ---------------------------------------------------------------------------
# Phase 2: LLM ISP plan generation (mocked)
# ---------------------------------------------------------------------------

class TestLLMPlan:
    def test_with_mock_llm(self):
        g = _build_test_graph()
        sg = simplify_web_graph(g, "http://localhost:3000")
        itree = InteractionTree()
        sg = extract_form_context(g, itree, sg, "http://localhost:3000")

        # Mock LLM backend
        mock_llm = MagicMock()
        mock_llm._backend = MagicMock()
        mock_llm._backend.chat.return_value = json.dumps([
            {
                "page_url": "/users/create",
                "test_name": "empty_name",
                "test_category": "omission",
                "input_values": {"name": ""},
                "expected_behavior": "validation_error",
            },
            {
                "page_url": "/login",
                "test_name": "sql_injection",
                "test_category": "injection",
                "input_values": {"email": "' OR 1=1 --"},
                "expected_behavior": "validation_error",
            },
        ])
        mock_llm._call_count = 0

        tests = generate_isp_plan(sg, mock_llm, "http://localhost:3000")
        assert len(tests) == 2
        assert tests[0].page_url == "http://localhost:3000/users/create"
        assert tests[1].test_category == "injection"

    def test_fallback_to_rules_on_error(self):
        g = _build_test_graph()
        sg = simplify_web_graph(g, "http://localhost:3000")
        itree = InteractionTree()
        sg = extract_form_context(g, itree, sg, "http://localhost:3000")

        # Mock LLM that raises
        mock_llm = MagicMock()
        mock_llm._backend = MagicMock()
        mock_llm._backend.chat.side_effect = RuntimeError("API error")
        mock_llm._call_count = 0

        tests = generate_isp_plan(sg, mock_llm, "http://localhost:3000")
        # Should fall back to rule-based plan
        assert len(tests) > 0

    def test_no_llm_backend(self):
        g = _build_test_graph()
        sg = simplify_web_graph(g, "http://localhost:3000")
        itree = InteractionTree()
        sg = extract_form_context(g, itree, sg, "http://localhost:3000")

        mock_llm = MagicMock()
        mock_llm._backend = None
        tests = generate_isp_plan(sg, mock_llm, "http://localhost:3000")
        assert len(tests) > 0  # rule-based fallback


# ---------------------------------------------------------------------------
# Phase 4: AuditReport
# ---------------------------------------------------------------------------

class TestAuditReport:
    def test_serialisation(self, tmp_path):
        r = AuditReport(
            timestamp="2025-01-01 00:00:00",
            aut_name="timeoff",
            aut_url="http://localhost:3000",
            graph_original_states=100,
            graph_simplified_states=40,
            input_pages_count=10,
            isp_tests_planned=50,
            isp_tests_executed=45,
            isp_tests_with_coverage_gain=5,
            total_line_delta=2.5,
            total_branch_delta=1.8,
            coverage_before_audit={"line": 65.0, "branch": 47.0},
            coverage_after_audit={"line": 67.5, "branch": 48.8},
        )
        outfile = str(tmp_path / "audit_report.json")
        r.save(outfile)
        assert os.path.exists(outfile)

        with open(outfile) as f:
            data = json.load(f)
        assert data["aut_name"] == "timeoff"
        assert data["phase_3_execution"]["total_line_delta"] == 2.5

    def test_isp_test_case_to_dict(self):
        tc = ISPTestCase(
            page_url="http://localhost:3000/form",
            test_name="test1",
            test_category="boundary",
            input_values={"email": "a" * 500},
            expected_behavior="validation_error",
            executed=True,
            actual_result="validation_error",
            coverage_delta_line=0.5,
            coverage_delta_branch=0.3,
        )
        d = tc.to_dict()
        assert d["executed"] is True
        assert d["coverage_delta_line"] == 0.5


# ---------------------------------------------------------------------------
# SimplifiedGraph serialisation
# ---------------------------------------------------------------------------

class TestSimplifiedGraphSerialisation:
    def test_to_dict(self):
        sg = SimplifiedGraph(
            total_states_original=100,
            total_states_simplified=40,
        )
        sg.input_pages["tpl_login"] = SimplifiedPage(
            url_template="http://localhost:3000/login",
            concrete_urls=["http://localhost:3000/login"],
            has_form=True,
            form_context=FormContext(
                page_title="Login",
                page_url="http://localhost:3000/login",
                field_names=["email", "password"],
                field_labels=["Email", "Password"],
                field_types=["input", "input"],
            ),
        )
        d = sg.to_dict()
        assert d["total_states_original"] == 100
        assert d["input_pages_count"] == 1


# ---------------------------------------------------------------------------
# Fuzzy field matching (Proposal B: Semantic Selector Resolver)
# ---------------------------------------------------------------------------

class TestFuzzyMatchField:
    def test_exact_id_match(self):
        live = [
            {"selector": "#email", "tag": "input", "id": "email", "name": "email",
             "label": "Email Address", "placeholder": "Enter email", "aria_label": ""},
            {"selector": "#pass", "tag": "input", "id": "pass", "name": "password",
             "label": "Password", "placeholder": "", "aria_label": ""},
        ]
        result = _fuzzy_match_field("#email", live)
        assert result is not None
        assert result["id"] == "email"

    def test_name_match(self):
        live = [
            {"selector": "input[name='user_email']", "tag": "input", "id": "",
             "name": "user_email", "label": "", "placeholder": "", "aria_label": ""},
        ]
        result = _fuzzy_match_field("user_email", live)
        assert result is not None
        assert result["name"] == "user_email"

    def test_label_contains(self):
        live = [
            {"selector": "#f1", "tag": "input", "id": "f1", "name": "em",
             "label": "Email Address", "placeholder": "", "aria_label": ""},
        ]
        result = _fuzzy_match_field("email address", live)
        assert result is not None
        assert result["id"] == "f1"

    def test_placeholder_match(self):
        live = [
            {"selector": "#f1", "tag": "input", "id": "f1", "name": "",
             "label": "", "placeholder": "Enter your email", "aria_label": ""},
        ]
        result = _fuzzy_match_field("enter your email", live)
        assert result is not None

    def test_no_match_returns_none(self):
        live = [
            {"selector": "#f1", "tag": "input", "id": "f1", "name": "username",
             "label": "Username", "placeholder": "user", "aria_label": ""},
        ]
        result = _fuzzy_match_field("XYZ_NONEXISTENT_FIELD", live)
        assert result is None

    def test_underscore_to_space(self):
        """#email_inp should match id=email_inp."""
        live = [
            {"selector": "#email_inp", "tag": "input", "id": "email_inp", "name": "",
             "label": "", "placeholder": "", "aria_label": ""},
        ]
        result = _fuzzy_match_field("#email_inp", live)
        assert result is not None
        assert result["id"] == "email_inp"


# ---------------------------------------------------------------------------
# URL validation in LLM plan (Proposal A: prevents hallucination)
# ---------------------------------------------------------------------------

class TestURLValidation:
    def test_hallucinated_url_rejected(self):
        g = _build_test_graph()
        sg = simplify_web_graph(g, "http://localhost:3000")
        itree = InteractionTree()
        sg = extract_form_context(g, itree, sg, "http://localhost:3000")

        mock_llm = MagicMock()
        mock_llm._backend = MagicMock()
        mock_llm._backend.chat.return_value = json.dumps([
            {
                "page_url": "/audit/email",
                "test_name": "hallucinated_test",
                "test_category": "boundary",
                "input_values": {"#start_date": "2023-10-10"},
                "expected_behavior": "validation_error",
            },
            {
                "page_url": "/login",
                "test_name": "valid_test",
                "test_category": "injection",
                "input_values": {"#email": "test"},
                "expected_behavior": "validation_error",
            },
        ])
        mock_llm._call_count = 0

        tests = generate_isp_plan(sg, mock_llm, "http://localhost:3000")
        urls = [t.page_url for t in tests]
        assert "http://localhost:3000/audit/email" not in urls
        assert any("login" in u for u in urls)

    def test_prompt_includes_valid_urls(self):
        g = _build_test_graph()
        sg = simplify_web_graph(g, "http://localhost:3000")
        itree = InteractionTree()
        sg = extract_form_context(g, itree, sg, "http://localhost:3000")

        mock_llm = MagicMock()
        mock_llm._backend = MagicMock()
        mock_llm._backend.chat.return_value = "[]"
        mock_llm._call_count = 0

        generate_isp_plan(sg, mock_llm, "http://localhost:3000")
        # Check LLM was called with valid_urls in prompt
        call_args = mock_llm._backend.chat.call_args
        user_prompt = call_args[0][1]
        assert "valid_urls" in user_prompt

    def test_form_context_labels_improved(self):
        """Labels should be human-readable, not raw CSS selectors."""
        g = _build_test_graph()
        sg = simplify_web_graph(g, "http://localhost:3000")
        itree = InteractionTree()
        sg = extract_form_context(g, itree, sg, "http://localhost:3000")

        for tpl, page in sg.input_pages.items():
            if page.form_context:
                for label in page.form_context.field_labels:
                    # Labels should not be raw CSS selectors like #email
                    assert not label.startswith("#"), f"Label '{label}' is still a raw CSS selector"


# ---------------------------------------------------------------------------
# JSON extraction robustness tests
# ---------------------------------------------------------------------------

class TestJSONExtraction:
    def test_markdown_code_block(self):
        from core.llm_service import _extract_json
        text = '```json\n[{"a": 1}]\n```'
        assert _extract_json(text) == [{"a": 1}]

    def test_unclosed_code_block(self):
        from core.llm_service import _extract_json
        text = '```json\n[{"a": 1}, {"b": 2}]\n'
        result = _extract_json(text)
        assert len(result) == 2

    def test_truncated_array(self):
        from core.llm_service import _extract_json
        text = '```json\n[{"a": 1}, {"b": 2}, {"c":'
        result = _extract_json(text)
        assert len(result) == 2  # recovers first 2 complete objects

    def test_js_repeat_expression(self):
        from core.llm_service import _sanitize_json, _extract_json
        raw = '{"val": "a".repeat(5)}'
        sanitized = _sanitize_json(raw)
        import json
        parsed = json.loads(sanitized)
        assert parsed["val"] == "aaaaa"

    def test_truncated_array_inner_brace(self):
        """Last '}' is from inner dict, not outer object — must skip it."""
        from core.llm_service import _extract_json
        text = '```json\n[{"url": "/a", "vals": {"x": 1}}, {"url": "/b", "vals": {"y": 2}, "extra":'
        result = _extract_json(text)
        assert isinstance(result, list)
        assert len(result) >= 1  # Should recover at least the first complete object
        assert result[0]["url"] == "/a"

    def test_js_repeat_with_concat(self):
        """Handle "a".repeat(5) + "@example.com" → "aaaaa@example.com"."""
        from core.llm_service import _sanitize_json
        import json
        raw = '{"email": "a".repeat(5) + "@example.com"}'
        result = json.loads(_sanitize_json(raw))
        assert result["email"] == "aaaaa@example.com"

    def test_plain_json(self):
        from core.llm_service import _extract_json
        text = '[{"x": 1}]'
        assert _extract_json(text) == [{"x": 1}]


# ---------------------------------------------------------------------------
# Mutation-Aware ISP: FormContext with select_options and existing_values
# ---------------------------------------------------------------------------

class TestMutationAwareFormContext:
    def test_select_options_in_to_dict(self):
        fc = FormContext(
            page_title="Create User",
            page_url="http://localhost:3000/users/create",
            field_names=["#name", "#dept"],
            field_labels=["Name", "Department"],
            field_types=["text", "select"],
            select_options={
                "#dept": [
                    {"value": "eng", "text": "Engineering"},
                    {"value": "hr", "text": "HR"},
                ]
            },
        )
        d = fc.to_dict()
        assert "select_options" in d
        assert "#dept" in d["select_options"]
        assert len(d["select_options"]["#dept"]) == 2
        assert d["select_options"]["#dept"][0]["value"] == "eng"

    def test_existing_values_in_to_dict(self):
        fc = FormContext(
            page_title="Edit User",
            page_url="http://localhost:3000/users/edit",
            field_names=["#name", "#email"],
            field_labels=["Name", "Email"],
            field_types=["text", "email"],
            existing_values={"#name": "John Doe", "#email": "john@example.com"},
        )
        d = fc.to_dict()
        assert "existing_values" in d
        assert d["existing_values"]["#name"] == "John Doe"

    def test_empty_options_not_in_dict(self):
        fc = FormContext(
            page_title="Login",
            page_url="http://localhost:3000/login",
            field_names=["#email"],
            field_labels=["Email"],
            field_types=["email"],
        )
        d = fc.to_dict()
        assert "select_options" not in d
        assert "existing_values" not in d

    def test_options_capped_at_10(self):
        fc = FormContext(
            page_title="Form",
            page_url="http://localhost:3000/form",
            field_names=["#dept"],
            field_labels=["Dept"],
            field_types=["select"],
            select_options={
                "#dept": [{"value": f"v{i}", "text": f"Dept {i}"} for i in range(20)]
            },
        )
        d = fc.to_dict()
        assert len(d["select_options"]["#dept"]) == 10


# ---------------------------------------------------------------------------
# Sequential ISP: SequentialISPTestCase
# ---------------------------------------------------------------------------

class TestSequentialISPTestCase:
    def test_to_dict(self):
        seq = SequentialISPTestCase(
            sequence_name="duplicate_submit",
            description="Submit twice to test duplicate handling",
            steps=[
                ISPTestCase(
                    page_url="http://localhost:3000/users/create",
                    test_name="first_submit",
                    test_category="stateful",
                    input_values={"#name": "John"},
                    expected_behavior="success",
                ),
                ISPTestCase(
                    page_url="http://localhost:3000/users/create",
                    test_name="duplicate_submit",
                    test_category="duplicate",
                    input_values={"#name": "John"},
                    expected_behavior="validation_error",
                ),
            ],
            executed=True,
            actual_result="completed",
        )
        d = seq.to_dict()
        assert d["sequence_name"] == "duplicate_submit"
        assert len(d["steps"]) == 2
        assert d["steps"][0]["test_category"] == "stateful"

    def test_rule_based_sequences(self):
        g = _build_test_graph()
        sg = simplify_web_graph(g, "http://localhost:3000")
        itree = InteractionTree()
        sg = extract_form_context(g, itree, sg, "http://localhost:3000")

        seqs = _generate_rule_based_sequences(sg, "http://localhost:3000")
        assert len(seqs) > 0
        # Every sequence should have ≥2 steps
        for s in seqs:
            assert len(s.steps) >= 2

    def test_sequential_llm_plan_fallback(self):
        """When LLM is unavailable, should fall back to rule-based sequences."""
        g = _build_test_graph()
        sg = simplify_web_graph(g, "http://localhost:3000")
        itree = InteractionTree()
        sg = extract_form_context(g, itree, sg, "http://localhost:3000")

        mock_llm = MagicMock()
        mock_llm._backend = None
        seqs = generate_sequential_isp_plan(sg, mock_llm, "http://localhost:3000")
        assert len(seqs) > 0

    def test_sequential_llm_plan_with_mock(self):
        g = _build_test_graph()
        sg = simplify_web_graph(g, "http://localhost:3000")
        itree = InteractionTree()
        sg = extract_form_context(g, itree, sg, "http://localhost:3000")

        mock_llm = MagicMock()
        mock_llm._backend = MagicMock()
        mock_llm._backend.chat.return_value = json.dumps([
            {
                "sequence_name": "create_then_duplicate",
                "description": "Create user, then create same user again",
                "steps": [
                    {
                        "page_url": "/users/create",
                        "test_name": "create_user",
                        "test_category": "stateful",
                        "input_values": {"#name": "Alice"},
                        "expected_behavior": "success",
                    },
                    {
                        "page_url": "/users/create",
                        "test_name": "duplicate_user",
                        "test_category": "duplicate",
                        "input_values": {"#name": "Alice"},
                        "expected_behavior": "validation_error",
                    },
                ],
            },
        ])
        mock_llm._call_count = 0
        seqs = generate_sequential_isp_plan(sg, mock_llm, "http://localhost:3000")
        assert any(s.sequence_name == "create_then_duplicate" for s in seqs)


# ---------------------------------------------------------------------------
# AuditReport with sequential fields
# ---------------------------------------------------------------------------

class TestAuditReportSequential:
    def test_sequential_in_report(self, tmp_path):
        r = AuditReport(
            timestamp="2025-01-01 00:00:00",
            aut_name="timeoff",
            aut_url="http://localhost:3000",
            sequential_tests_executed=3,
            sequential_tests_with_gain=1,
            sequential_results=[{"sequence_name": "test_seq"}],
        )
        d = r.to_dict()
        assert "sequential_results" in d
        assert d["phase_3b_sequential_execution"]["sequences_executed"] == 3

    def test_no_sequential_in_report_when_empty(self):
        r = AuditReport(
            timestamp="2025-01-01 00:00:00",
            aut_name="timeoff",
            aut_url="http://localhost:3000",
        )
        d = r.to_dict()
        assert "sequential_results" not in d


if __name__ == "__main__":
    pytest.main([__file__, "-v"])


# ===========================================================================
# LLM Field Classifier tests
# ===========================================================================

class TestLLMFieldClassifier:
    """Unit tests for core.llm_field_classifier."""

    def test_field_key_normalization(self):
        c = LLMFieldClassifier()
        assert c._field_key("#department", "text") == "department|text"
        assert c._field_key("leave_type", "select") == "leave_type|select"
        assert c._field_key("#my-field", "TEXT") == "my-field|text"

    def test_heuristic_classify_select(self):
        cls = LLMFieldClassifier._heuristic_classify(
            {"name": "dept_select", "type": "select", "label": "", "placeholder": ""}
        )
        assert cls.semantic_role == "SELECT_OPTION"
        assert cls.source == "heuristic"
        assert len(cls.valid_values) > 0

    def test_heuristic_classify_number(self):
        cls = LLMFieldClassifier._heuristic_classify(
            {"name": "quantity", "type": "number", "label": "", "placeholder": ""}
        )
        assert cls.semantic_role == "NUMBER_INPUT"
        assert cls.source == "heuristic"

    def test_heuristic_classify_date(self):
        cls = LLMFieldClassifier._heuristic_classify(
            {"name": "start_date", "type": "date", "label": "", "placeholder": ""}
        )
        assert cls.semantic_role == "DATE_INPUT"
        assert "2025" in cls.fill_value

    def test_heuristic_classify_text_fallback(self):
        cls = LLMFieldClassifier._heuristic_classify(
            {"name": "custom_field", "type": "text", "label": "", "placeholder": ""}
        )
        assert cls.semantic_role == "TEXT_INPUT"
        assert cls.fill_value  # not empty

    def test_classify_fields_no_llm_uses_heuristic(self):
        c = LLMFieldClassifier()
        results = c.classify_fields(
            unknown_fields=[
                {"name": "amount", "type": "number", "label": "Amount", "placeholder": ""},
                {"name": "note", "type": "text", "label": "Note", "placeholder": ""},
            ],
            page_url="http://localhost:3000/leave",
            page_title="Leave Request",
            known_fields=["START_DATE", "END_DATE"],
            llm_service=None,
            aut_url="http://localhost:3000",
        )
        assert len(results) == 2
        # amount → NUMBER_INPUT, note → TEXT_INPUT
        amount_key = c._field_key("amount", "number")
        note_key = c._field_key("note", "text")
        assert results[amount_key].semantic_role == "NUMBER_INPUT"
        assert results[note_key].semantic_role == "TEXT_INPUT"

    def test_cache_hit_skip_llm(self):
        c = LLMFieldClassifier()
        # Pre-seed cache
        key = c._field_key("dept", "select")
        c._field_cache[key] = FieldClassification(
            semantic_role="DEPARTMENT",
            fill_value="Engineering",
            source="llm",
        )
        results = c.classify_fields(
            unknown_fields=[{"name": "dept", "type": "select", "label": "", "placeholder": ""}],
            page_url="http://localhost:3000/leave",
            page_title="Leave",
            known_fields=[],
            llm_service=None,
        )
        assert results[key].semantic_role == "DEPARTMENT"
        assert results[key].fill_value == "Engineering"

    def test_get_cached(self):
        c = LLMFieldClassifier()
        assert c.get_cached("missing", "text") is None
        c._field_cache[c._field_key("dept", "select")] = FieldClassification(
            semantic_role="DEPARTMENT", fill_value="HR"
        )
        result = c.get_cached("dept", "select")
        assert result is not None
        assert result.semantic_role == "DEPARTMENT"

    def test_clear_resets_cache(self):
        c = LLMFieldClassifier()
        c._field_cache["x|text"] = FieldClassification(semantic_role="X")
        c._page_cache["/leave"] = PageClassification(page_type="LEAVE_FORM")
        c._call_count = 5
        c.clear()
        assert len(c._field_cache) == 0
        assert len(c._page_cache) == 0
        assert c._call_count == 0

    def test_stats(self):
        c = LLMFieldClassifier()
        c._field_cache["a|text"] = FieldClassification(semantic_role="A")
        c._page_cache["/x"] = PageClassification(page_type="X")
        c._call_count = 3
        s = c.stats
        assert s["cached_fields"] == 1
        assert s["cached_pages"] == 1
        assert s["llm_calls"] == 3

    def test_classify_fields_with_mock_llm(self):
        """Test LLM-based classification with mocked LLM backend."""
        c = LLMFieldClassifier()
        mock_llm = MagicMock()
        mock_llm._backend = MagicMock()
        mock_llm._backend.chat.return_value = json.dumps([
            {
                "field_key": "dept",
                "semantic_role": "DEPARTMENT",
                "description": "Department selector",
                "valid_values": ["Engineering", "HR"],
                "invalid_values": ["", "xyz"],
                "fill_value": "Engineering",
            }
        ])
        mock_llm._call_count = 0

        results = c.classify_fields(
            unknown_fields=[{"name": "dept", "type": "select", "label": "Department", "placeholder": ""}],
            page_url="http://localhost:3000/leave",
            page_title="Leave Request",
            known_fields=["START_DATE"],
            llm_service=mock_llm,
            aut_url="http://localhost:3000",
        )
        dept_key = c._field_key("dept", "select")
        assert dept_key in results
        assert results[dept_key].semantic_role == "DEPARTMENT"
        assert results[dept_key].source == "llm"
        mock_llm._backend.chat.assert_called_once()

    def test_classify_page_no_llm_returns_none(self):
        c = LLMFieldClassifier()
        result = c.classify_page(
            page_url="http://localhost:3000/unknown",
            page_title="Unknown",
            text_snippet="Some text",
            field_summary="2 text fields",
            llm_service=None,
        )
        assert result is None

    def test_classify_page_cache_hit(self):
        c = LLMFieldClassifier()
        c._page_cache["/leave"] = PageClassification(
            page_type="LEAVE_FORM",
            description="Leave request form",
        )
        result = c.classify_page(
            page_url="http://localhost:3000/leave",
            page_title="Leave",
            text_snippet="",
            field_summary="",
            llm_service=None,
        )
        assert result is not None
        assert result.page_type == "LEAVE_FORM"


class TestSingletonClassifier:
    """Test the global singleton accessor functions."""

    def test_get_returns_same_instance(self):
        clear_llm_field_classifier()
        a = get_llm_field_classifier()
        b = get_llm_field_classifier()
        assert a is b

    def test_clear_resets_global_cache(self):
        c = get_llm_field_classifier()
        c._field_cache["test|text"] = FieldClassification(semantic_role="TEST")
        assert len(c._field_cache) > 0
        clear_llm_field_classifier()
        assert len(c._field_cache) == 0
