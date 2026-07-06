import json

from core.llm_service import LLMFormService


def test_planning_only_initializes_backend_without_enabling_form_features(monkeypatch):
    backend = object()
    monkeypatch.setenv("LLM_PLANNING", "1")
    monkeypatch.setenv("LLM_CLASSIFY", "0")
    monkeypatch.setenv("LLM_FILL", "0")
    monkeypatch.setenv("LLM_DIAGNOSTIC", "0")
    monkeypatch.setattr("core.llm_service._build_backend", lambda: backend)

    service = LLMFormService()

    assert service._backend is backend
    assert service.planning_enabled is True
    assert service.classify_enabled is False
    assert service.fill_enabled is False


class StubBackend:
    def __init__(self, resp_text: str):
        self._resp = resp_text

    def chat(self, system: str, user: str, *, temperature: float = 0.3, max_tokens: int = 1024) -> str:
        return self._resp


def test_detect_business_logic_simple():
    svc = LLMFormService()
    svc._backend = StubBackend('["UNIQUENESS_CONFLICT", "PRIVILEGE_ESCALATION"]')
    svc._fill_enabled = True

    fields = [
        {"selector": "#email", "semantic_role": "EMAIL", "html_type": "text", "label_text": "Email"},
    ]
    out = svc.detect_business_logic(fields, page_url="http://app.local/form", page_title="Test Form", visible_text="Enter an existing email")
    assert isinstance(out, list)
    assert "UNIQUENESS_CONFLICT" in out
    assert "PRIVILEGE_ESCALATION" in out


def test_generate_adversarial_combos_parse():
    svc = LLMFormService()
    json_resp = json.dumps([
        {"business_logic": "UNIQUENESS_CONFLICT", "combos": [{"EMAIL": "dup@test.local"}]},
        {"business_logic": "TEMPORAL_ANOMALY", "combos": [{"START_DATE": "2025-12-31", "END_DATE": "2025-01-01"}]},
    ])
    svc._backend = StubBackend(json_resp)
    svc._fill_enabled = True

    fields = [
        {"selector": "#email", "semantic_role": "EMAIL", "html_type": "text", "label_text": "Email"},
        {"selector": "#start", "semantic_role": "START_DATE", "html_type": "date", "label_text": "Start"},
        {"selector": "#end", "semantic_role": "END_DATE", "html_type": "date", "label_text": "End"},
    ]
    combos = svc.generate_adversarial_combos(fields, ["UNIQUENESS_CONFLICT", "TEMPORAL_ANOMALY"], page_url="/form")
    assert isinstance(combos, list)
    assert any(c.get("EMAIL") == "dup@test.local" for c in combos)
    assert any(c.get("START_DATE") == "2025-12-31" and c.get("END_DATE") == "2025-01-01" for c in combos)
    # Check LLM tags present
    assert any(c.get("_isp_tier") == "llm" for c in combos)
