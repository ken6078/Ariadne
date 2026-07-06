from __future__ import annotations

from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any, Dict, List
import hashlib
import json
import re

from .core import Action, ActionIntent, ActionSemantic, PlanningStatus, Resource, StateNode
from .ports import ActionCommand, IAuditor
from .use_cases import FailureSignal, ResourceMissingError, ViewportPort


ElementSemantic = ActionSemantic


@dataclass
class ActionableElement:
    element_id: str
    tag: str
    text: str = ""
    attributes: Dict[str, Any] = field(default_factory=dict)
    semantic: ActionSemantic = ActionSemantic.CONSUMER


class SemanticAnalyzer:
    def to_action(self, llm_output: str | Dict[str, Any], default_goal: str = "") -> Action:
        parsed = self._parse_output(llm_output)
        goal = str(parsed.get("goal") or parsed.get("goal_id") or default_goal or "unknown_goal")
        action_type = str(parsed.get("action") or parsed.get("action_name") or "noop")
        target = str(
            parsed.get("target_locator")
            or parsed.get("target")
            or parsed.get("selector")
            or ""
        )
        params = dict(parsed.get("params") or parsed.get("arguments") or {})
        if not isinstance(params, dict):
            params = {"value": params}

        semantic = self._infer_semantic(action_type=action_type, text_payload=str(parsed))
        return Action(
            goal=goal,
            action_type=action_type,
            target_locator=target,
            semantic=semantic,
            parameters=params,
        )

    def _parse_output(self, llm_output: str | Dict[str, Any]) -> Dict[str, Any]:
        if isinstance(llm_output, dict):
            return llm_output

        text = llm_output.strip()
        if not text:
            return {}

        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return self._parse_natural_language(text)

    def _parse_natural_language(self, text: str) -> Dict[str, Any]:
        lower = text.lower()

        if "click" in lower:
            return {"action": "click", "target": text, "params": {"instruction": text}}
        if "type" in lower or "fill" in lower or "input" in lower:
            return {"action": "fill", "target": text, "params": {"instruction": text}}
        if "navigate" in lower or "open" in lower:
            return {"action": "navigate", "target": text, "params": {"instruction": text}}
        return {"action": "noop", "target": "", "params": {"instruction": text}}

    def _infer_semantic(self, action_type: str, text_payload: str) -> ActionSemantic:
        combined = f"{action_type.lower()} {text_payload.lower()}"
        producer_hints = ["fill", "type", "input", "create", "generate", "set"]
        consumer_hints = ["click", "submit", "delete", "consume", "checkout", "send"]

        if any(h in combined for h in producer_hints):
            return ActionSemantic.PRODUCER
        if any(h in combined for h in consumer_hints):
            return ActionSemantic.CONSUMER
        return ActionSemantic.CONSUMER


class _SimpleHTMLCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.elements: List[Dict[str, Any]] = []

    def handle_starttag(self, tag: str, attrs: List[tuple[str, str | None]]) -> None:
        self.elements.append(
            {
                "tag": tag,
                "attributes": {k: (v if v is not None else "") for k, v in attrs},
                "text": "",
            }
        )

    def handle_data(self, data: str) -> None:
        content = data.strip()
        if content and self.elements:
            self.elements[-1]["text"] = f"{self.elements[-1]['text']} {content}".strip()


class DOMParser:
    _INTERACTIVE_TAGS = frozenset({"a", "button", "input", "select", "textarea", "form", "option"})
    _STATE_VALUE_NOISE_RE = re.compile(
        r"""
        \d{4}[-/]\d{1,2}[-/]\d{1,2}            |
        \d{1,2}:\d{2}(:\d{2})?                 |
        \b[0-9a-f]{8,}\b                       |
        \b(?=[A-Za-z]*\d)(?=\d*[A-Za-z])[A-Za-z0-9_-]{8,}\b |
        \b[A-Za-z0-9_-]{20,}\b                |
        \b\d{6,}\b
        """,
        re.VERBOSE | re.IGNORECASE,
    )
    _STATE_ATTRS = ("type", "name", "role", "id", "for", "aria-label", "placeholder", "href", "action", "method")

    def parse(self, html: str, url: str) -> StateNode:
        """Build a stable state node keyed by interaction skeleton, not full page text.

        This intentionally favors exploration-relevant structure over volatile
        content. Cross-page side effects such as badges, timestamps, counters,
        or short toast text should not split the state space when the URL and
        actionable controls remain effectively the same.
        """
        simplified = self._collect_elements(html)
        resources = self._extract_resources(simplified)
        state_key = self._state_key(html=html, url=url, elements=simplified)
        ui_hash = hashlib.sha256(state_key.encode("utf-8")).hexdigest()[:16]
        return StateNode(ui_hash=ui_hash, url=url, captured_resources=resources)

    def abstraction_signature(self, html: str, url: str) -> str:
        """Return a URL-agnostic signature for near-duplicate page clustering."""
        elements = self._collect_elements(html)
        interactive_tokens = self._cluster_signature_tokens(elements)
        if interactive_tokens:
            skeleton = "||".join(interactive_tokens[:160])
        else:
            skeleton = self._structure_only_signature(html)
        return hashlib.sha256(skeleton.encode("utf-8")).hexdigest()[:16]

    def to_actionable_elements(self, html: str) -> List[ActionableElement]:
        elements = self._collect_elements(html)
        actionable: List[ActionableElement] = []
        for index, element in enumerate(elements):
            semantic = self._infer_semantic(
                tag=element["tag"],
                text=element["text"],
                attributes=element["attributes"],
            )
            actionable.append(
                ActionableElement(
                    element_id=str(element["attributes"].get("id") or f"elem-{index}"),
                    tag=element["tag"],
                    text=element["text"],
                    attributes=element["attributes"],
                    semantic=semantic,
                )
            )
        return actionable

    def _collect_elements(self, html: str) -> List[Dict[str, Any]]:
        parser = _SimpleHTMLCollector()
        parser.feed(html or "")
        return parser.elements

    def _state_key(self, html: str, url: str, elements: List[Dict[str, Any]]) -> str:
        from core.classifiers import normalize_url as _normalize_url

        normalized_url = _normalize_url(url or "")
        interactive_tokens = self._interactive_signature_tokens(elements)
        if interactive_tokens:
            skeleton = "||".join(interactive_tokens[:160])
        else:
            # Fallback for read-only pages with little/no interactive structure.
            skeleton = self._structure_only_signature(html)
        return f"{normalized_url}|{skeleton}"

    def _structure_only_signature(self, html: str) -> str:
        from core.sitemap import _TagStructureCollector

        collector = _TagStructureCollector()
        try:
            collector.feed(html or "")
        except Exception:
            pass
        return " ".join(collector.parts)

    def _interactive_signature_tokens(self, elements: List[Dict[str, Any]]) -> List[str]:
        tokens: set[str] = set()
        for element in elements:
            tag = str(element.get("tag", "") or "").lower()
            if tag not in self._INTERACTIVE_TAGS:
                continue
            attrs = element.get("attributes") or {}
            token_parts = [tag]
            for name in self._STATE_ATTRS:
                raw_value = attrs.get(name)
                stable_value = self._canonical_state_value(name, raw_value)
                if stable_value:
                    token_parts.append(f"{name}={stable_value}")
            # Fallback to short visible labels for bare buttons/links with no stable attrs.
            if len(token_parts) == 1:
                stable_text = self._canonical_state_value("text", element.get("text", ""))
                if stable_text:
                    token_parts.append(f"text={stable_text[:24]}")
            token = "|".join(part for part in token_parts if part)
            if token:
                tokens.add(token)
        return sorted(tokens)

    def _cluster_signature_tokens(self, elements: List[Dict[str, Any]]) -> List[str]:
        tokens: set[str] = set()
        cluster_attrs = ("type", "name", "role", "aria-label", "placeholder")
        for element in elements:
            tag = str(element.get("tag", "") or "").lower()
            if tag not in self._INTERACTIVE_TAGS:
                continue
            token_parts = [tag]
            attrs = element.get("attributes") or {}
            for name in cluster_attrs:
                stable_value = self._canonical_state_value(name, attrs.get(name))
                if stable_value:
                    token_parts.append(f"{name}={stable_value}")
            stable_text = self._canonical_state_value("text", element.get("text", ""))
            if stable_text:
                token_parts.append(f"text={stable_text[:24]}")
            token = "|".join(part for part in token_parts if part)
            if token:
                tokens.add(token)
        return sorted(tokens)

    def _canonical_state_value(self, name: str, value: Any) -> str:
        if value is None:
            return ""

        raw = " ".join(str(value).lower().split())
        if not raw:
            return ""

        if name in {"href", "action"}:
            from core.classifiers import normalize_url as _normalize_url
            raw = _normalize_url(raw)

        raw = re.sub(r":nth-(child|of-type)\(\d+\)", r":nth-\1(*)", raw)
        raw = self._STATE_VALUE_NOISE_RE.sub("", raw)
        raw = re.sub(r"\d{2,}", ":n", raw)
        raw = re.sub(r"[_-]:n(?=[_-])", "_:n", raw)
        raw = re.sub(r"\s+", " ", raw).strip(" -_|:/")
        return raw[:96]

    def _extract_resources(self, elements: List[Dict[str, Any]]) -> List[Resource]:
        resources: List[Resource] = []
        for element in elements:
            attrs = element["attributes"]
            marker = " ".join(str(value).lower() for value in attrs.values())
            if any(k in marker for k in ["user", "email", "account"]):
                resources.append(Resource(type="CREDENTIAL_USERNAME", value={"hint": marker}))
            if any(k in marker for k in ["pass", "password"]):
                resources.append(Resource(type="CREDENTIAL_PASSWORD", value={"hint": marker}))
            if any(k in marker for k in ["otp", "token", "code"]):
                resources.append(Resource(type="AUTH_TOKEN_HINT", value={"hint": marker}))
            data_resource = attrs.get("data-resource")
            if data_resource:
                resources.append(Resource(type=str(data_resource), value={"source": "data-resource"}))
        return resources

    def _infer_semantic(self, tag: str, text: str, attributes: Dict[str, Any]) -> ActionSemantic:
        attr_text = " ".join(str(value).lower() for value in attributes.values())
        combined = f"{tag} {text.lower()} {attr_text}"

        producer_hints = ["input", "textarea", "select", "upload", "create", "generate", "type"]
        consumer_hints = ["button", "submit", "search", "send", "delete", "consume", "checkout", "click"]

        if any(hint in combined for hint in producer_hints):
            return ActionSemantic.PRODUCER
        if any(hint in combined for hint in consumer_hints):
            return ActionSemantic.CONSUMER
        return ActionSemantic.CONSUMER


class FailureTranslator:
    def to_failure_signal(self, error: Exception, failed_goal: str) -> FailureSignal:
        message = str(error)
        lower_msg = message.lower()

        missing_resource = ""
        if "timeout" in lower_msg or "not found" in lower_msg or "selector" in lower_msg:
            missing_resource = "dom_element"
        elif "text not found" in lower_msg:
            missing_resource = "text_content"
        elif "login" in lower_msg or "credential" in lower_msg:
            missing_resource = "CREDENTIAL"

        return FailureSignal(
            failed_goal=failed_goal,
            reason=message,
            missing_resource_type=missing_resource,
        )

    def to_resource_missing_error(self, error: Exception) -> ResourceMissingError:
        signal = self.to_failure_signal(error, failed_goal="unknown")
        resource_type = signal.missing_resource_type or "unknown"
        return ResourceMissingError(resource_type=resource_type, detail=str(error))


@dataclass
class VerificationResult:
    status: PlanningStatus
    error_context: str = ""
    evidence: Dict[str, Any] = field(default_factory=dict)


class ResourceAwareViewport(ViewportPort):
    def filter_dom_by_goal(
        self,
        raw_dom: Dict[str, Any] | List[Dict[str, Any]],
        current_node: Any,
    ) -> List[Dict[str, Any]]:
        elements = self._flatten_dom(raw_dom)
        required_resources = self._required_resources(current_node)
        required_tokens = self._resource_tokens(required_resources)

        filtered: List[Dict[str, Any]] = []
        for element in elements:
            if self._is_noise(element):
                continue
            if not self._is_interactive(element):
                continue
            if required_tokens and not self._matches_required_tokens(element, required_tokens):
                continue
            filtered.append(self._simplify_element(element))

        if filtered:
            return filtered

        fallback = [
            self._simplify_element(element)
            for element in elements
            if self._is_interactive(element) and not self._is_noise(element)
        ]
        return fallback

    def _flatten_dom(self, raw_dom: Dict[str, Any] | List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if isinstance(raw_dom, list):
            return [element for element in raw_dom if isinstance(element, dict)]

        flattened: List[Dict[str, Any]] = []

        def walk(node: Dict[str, Any]) -> None:
            if not isinstance(node, dict):
                return
            flattened.append(node)
            for child in node.get("children", []) or []:
                walk(child)

        walk(raw_dom)
        return flattened

    def _required_resources(self, current_node: Any) -> List[str]:
        if hasattr(current_node, "required_resources"):
            resources = getattr(current_node, "required_resources")
            if resources:
                return list(resources)
        if hasattr(current_node, "pre_conditions"):
            return list(getattr(current_node, "pre_conditions") or [])
        return []

    def _resource_tokens(self, required_resources: List[str]) -> List[str]:
        token_map = {
            "EMAIL": ["email", "e-mail", "mail", "user"],
            "PASSWORD": ["password", "pass", "pwd"],
            "USERNAME": ["user", "username", "account", "login"],
            "OTP": ["otp", "code", "token", "verify"],
            "SEARCH_QUERY": ["search", "query", "keyword"],
        }

        tokens: List[str] = []
        for resource in required_resources:
            normalized = str(resource).upper()
            tokens.extend(token_map.get(normalized, []))
            split_tokens = [seg.lower() for seg in re.split(r"[_\-\s]+", str(resource)) if seg]
            tokens.extend(split_tokens)
        deduped: List[str] = []
        for token in tokens:
            if token not in deduped:
                deduped.append(token)
        return deduped

    def _is_noise(self, element: Dict[str, Any]) -> bool:
        tag = str(element.get("tag") or element.get("tagName") or "").lower()
        attributes = element.get("attributes") or {}
        text = str(element.get("text") or element.get("innerText") or "").lower()
        combined = " ".join(
            [tag, text, str(attributes.get("id", "")).lower(), str(attributes.get("class", "")).lower()]
        )

        noise_keywords = ["footer", "advert", "banner", "promo", "sidebar", "breadcrumb"]
        if any(keyword in combined for keyword in noise_keywords):
            return True
        return tag in {"footer", "aside", "nav"}

    def _is_interactive(self, element: Dict[str, Any]) -> bool:
        tag = str(element.get("tag") or element.get("tagName") or "").lower()
        if tag in {"input", "textarea", "select", "button", "a"}:
            return True
        attributes = element.get("attributes") or {}
        role = str(attributes.get("role", "")).lower()
        return role in {"button", "textbox", "link", "combobox"}

    def _matches_required_tokens(self, element: Dict[str, Any], required_tokens: List[str]) -> bool:
        attributes = element.get("attributes") or {}
        text = str(element.get("text") or element.get("innerText") or "")
        content = " ".join(
            [
                text.lower(),
                " ".join(str(value).lower() for value in attributes.values()),
            ]
        )
        return any(token in content for token in required_tokens)

    def _simplify_element(self, element: Dict[str, Any]) -> Dict[str, Any]:
        attributes = element.get("attributes") or {}
        allowed_attrs = {
            key: attributes[key]
            for key in ["id", "name", "type", "placeholder", "role", "aria-label", "class"]
            if key in attributes
        }
        return {
            "tag": str(element.get("tag") or element.get("tagName") or "").lower(),
            "text": str(element.get("text") or element.get("innerText") or "")[:200],
            "attributes": allowed_attrs,
        }


class VerificationAuditor(IAuditor):
    def audit_action(
        self,
        browser_state: Dict,
        intent: ActionIntent,
    ) -> PlanningStatus:
        return self.verify_action_result(page_proxy=browser_state, action_intent=intent).status

    def verify_action_result(
        self,
        page_proxy: Dict[str, Any],
        action_intent: Dict[str, Any] | Action | ActionIntent,
    ) -> VerificationResult:
        status_code = page_proxy.get("status_code")
        page_text = str(page_proxy.get("text") or page_proxy.get("html") or "")
        error_message = str(page_proxy.get("error") or "")

        if error_message:
            return VerificationResult(
                status=PlanningStatus.FAILED,
                error_context=error_message,
                evidence={"source": "error", "action": self._intent_name(action_intent)},
            )

        if isinstance(status_code, int) and status_code >= 400:
            return VerificationResult(
                status=PlanningStatus.FAILED,
                error_context=f"HTTP {status_code}",
                evidence={"status_code": status_code, "action": self._intent_name(action_intent)},
            )

        lower_text = page_text.lower()
        failure_markers = ["error", "invalid", "failed", "timeout", "not found", "exception"]
        if any(marker in lower_text for marker in failure_markers):
            return VerificationResult(
                status=PlanningStatus.FAILED,
                error_context="Detected failure marker in page content",
                evidence={"markers": [m for m in failure_markers if m in lower_text]},
            )

        success_markers = ["success", "completed", "saved", "submitted", "welcome"]
        if any(marker in lower_text for marker in success_markers):
            return VerificationResult(
                status=PlanningStatus.SUCCESS,
                evidence={"markers": [m for m in success_markers if m in lower_text]},
            )

        if isinstance(status_code, int) and 200 <= status_code < 400:
            return VerificationResult(
                status=PlanningStatus.SUCCESS,
                evidence={"status_code": status_code, "action": self._intent_name(action_intent)},
            )

        return VerificationResult(
            status=PlanningStatus.FAILED,
            error_context="Unable to verify action result from provided evidence",
            evidence={"action": self._intent_name(action_intent)},
        )

    def _intent_name(self, action_intent: Dict[str, Any] | Action | ActionIntent) -> str:
        if isinstance(action_intent, ActionIntent):
            return action_intent.action_type
        if isinstance(action_intent, Action):
            return action_intent.action_type
        return str(action_intent.get("action") or action_intent.get("action_type") or "unknown")


class WebPageAdapter:
    def __init__(self) -> None:
        self._parser = DOMParser()

    def to_actionable_elements(self, dom_input: Dict[str, Any] | List[Dict[str, Any]]) -> List[ActionableElement]:
        raw_elements = self._flatten_dom(dom_input)
        actionable: List[ActionableElement] = []
        for index, raw in enumerate(raw_elements):
            element_id = str(raw.get("id") or raw.get("element_id") or f"elem-{index}")
            tag = str(raw.get("tag") or raw.get("tagName") or "unknown").lower()
            text = str(raw.get("text") or raw.get("innerText") or "")
            attributes = dict(raw.get("attributes") or {})
            semantic = self._parser._infer_semantic(tag=tag, text=text, attributes=attributes)
            actionable.append(
                ActionableElement(
                    element_id=element_id,
                    tag=tag,
                    text=text,
                    attributes=attributes,
                    semantic=semantic,
                )
            )
        return actionable

    def translate_tool_error(self, error: Exception) -> ResourceMissingError:
        return FailureTranslator().to_resource_missing_error(error)

    def _flatten_dom(self, dom_input: Dict[str, Any] | List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        if isinstance(dom_input, list):
            return dom_input

        flattened: List[Dict[str, Any]] = []

        def walk(node: Dict[str, Any]) -> None:
            if not isinstance(node, dict):
                return
            flattened.append(node)
            for child in node.get("children", []) or []:
                walk(child)

        walk(dom_input)
        return flattened

class LLMResponseAdapter:
    def to_command(self, llm_output: str | Dict[str, Any], default_goal_id: str = "") -> ActionCommand:
        action = SemanticAnalyzer().to_action(llm_output, default_goal=default_goal_id)
        params = dict(action.parameters)
        if action.target_locator and "target" not in params:
            params["target"] = action.target_locator
        return ActionCommand(
            goal_id=action.goal,
            action_name=action.action_type,
            params=params,
        )
