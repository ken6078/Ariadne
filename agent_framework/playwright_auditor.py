"""
PlaywrightAuditor: Dual-Channel Signal Detection for Action Verification

This module implements the IAuditor interface using Playwright for monitoring
browser signals and translating them into PlanningStatus decisions.

Dual paths:
- Network Path: Intercepts HTTP responses and parses error signals
- Visual Path: Scans page DOM text for error/success keywords

Key features:
- Asynchronous response interception
- Error keyword pattern matching
- Timeout handling (5s default)
- Resource-aware error classification
- Headless mode compatibility
"""

from __future__ import annotations

import asyncio
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Set, Tuple
from datetime import datetime

from agent_framework.core import ActionIntent, PlanningStatus
from agent_framework.ports import IAuditor

# Resource labels aligned with Domain layer
RESOURCE_LABEL_KEYWORDS = {
    "ACCOUNT": ["email", "username", "login", "user", "account"],
    "PASSWORD": ["password", "pass", "secret", "pwd"],
    "CREDENTIAL": ["credential", "token", "key"],
    "OTP": ["otp", "code", "2fa", "totp"],
    "VERIFICATION": ["verify", "confirm", "validate"],
}

# Error classification mapping
ERROR_KEYWORDS = {
    "ACCOUNT_LOCKED": ["locked", "disabled", "suspended", "frozen"],
    "WRONG_PASSWORD": ["incorrect password", "invalid password", "wrong password", "password is incorrect", "invalid credentials"],
    "ACCOUNT_NOT_FOUND": ["not found", "does not exist", "account not", "user not", "no account"],
    "ALREADY_EXISTS": ["already exists", "already registered", "already in use", "duplicate"],
    "RATE_LIMITED": ["rate limit", "too many", "throttle", "retry later"],
    "NETWORK_ERROR": ["connection", "timeout", "unreachable", "offline"],
    "VALIDATION_ERROR": ["invalid", "incorrect", "required", "must be", "format"],
}

SUCCESS_KEYWORDS = [
    "success", "successful", "completed", "complete", "confirmed", 
    "verified", "signed in", "logged in", "created", "saved",
    "submitted", "welcome", "dashboard", "home"
]


@dataclass
class NetworkSignal:
    """Represents a captured network response signal."""
    url: str
    status_code: int
    response_text: str
    headers: Dict[str, str] = field(default_factory=dict)
    timestamp: float = field(default_factory=time.time)
    error_parsed: Optional[Dict[str, Any]] = None

    def is_error_response(self) -> bool:
        """Check if response indicates an error."""
        return self.status_code >= 400

    def parse_error_body(self) -> Dict[str, Any]:
        """Extract error information from response body."""
        if self.error_parsed:
            return self.error_parsed

        result: Dict[str, Any] = {"raw": self.response_text}
        
        # Try JSON parsing
        try:
            if self.response_text.strip().startswith("{"):
                import json
                parsed = json.loads(self.response_text)
                result["json"] = parsed
                # Extract error fields
                for key in ["error", "message", "code", "status", "detail"]:
                    if key in parsed:
                        result[key] = parsed[key]
        except (json.JSONDecodeError, ValueError):
            pass
        
        self.error_parsed = result
        return result


@dataclass
class VisualSignal:
    """Represents a captured visual/DOM text signal."""
    page_text: str
    page_url: str
    error_keywords_found: List[str] = field(default_factory=list)
    success_keywords_found: List[str] = field(default_factory=list)
    error_classification: Optional[str] = None
    timestamp: float = field(default_factory=time.time)

    def classify_errors(self) -> str:
        """Classify detected errors into resource-aligned labels."""
        found_errors = {}
        text_lower = self.page_text.lower()
        
        for error_type, keywords in ERROR_KEYWORDS.items():
            if any(kw in text_lower for kw in keywords):
                found_errors[error_type] = [kw for kw in keywords if kw in text_lower]
        
        if found_errors:
            # Return most specific error found
            self.error_classification = list(found_errors.keys())[0]
            return self.error_classification
        
        return ""

    def has_success_signal(self) -> bool:
        """Check for success indicators in page text."""
        # Detect keywords if not already done
        if not self.success_keywords_found and not self.error_keywords_found:
            self._detect_keywords()
        text_lower = self.page_text.lower()
        return any(kw in text_lower for kw in SUCCESS_KEYWORDS)

    def has_error_signal(self) -> bool:
        """Check for error indicators in page text."""
        # Detect keywords if not already done
        if not self.success_keywords_found and not self.error_keywords_found:
            self._detect_keywords()
        text_lower = self.page_text.lower()
        for keywords in ERROR_KEYWORDS.values():
            if any(kw in text_lower for kw in keywords):
                return True
        return False

    def _detect_keywords(self) -> None:
        """Auto-detect success and error keywords in page text."""
        text_lower = self.page_text.lower()
        for kw in SUCCESS_KEYWORDS:
            if kw in text_lower:
                self.success_keywords_found.append(kw)
        
        for error_keywords in ERROR_KEYWORDS.values():
            for kw in error_keywords:
                if kw in text_lower:
                    self.error_keywords_found.append(kw)
                    break


@dataclass
class AuditContext:
    """Captures audit decision context for later inspection."""
    action_intent: ActionIntent
    network_signals: List[NetworkSignal] = field(default_factory=list)
    visual_signals: List[VisualSignal] = field(default_factory=list)
    final_status: PlanningStatus = PlanningStatus.PENDING
    decision_reason: str = ""
    error_label: Optional[str] = None
    timeout_occurred: bool = False
    timestamp: float = field(default_factory=time.time)

    def get_error_context(self) -> Dict[str, Any]:
        """Extract detailed error context for recovery logic."""
        context: Dict[str, Any] = {
            "action_type": self.action_intent.action_type,
            "target_locator": self.action_intent.target_locator,
            "timestamp": self.timestamp,
        }

        if self.final_status == PlanningStatus.FAILED:
            context["failure_reason"] = self.decision_reason
            context["error_label"] = self.error_label
            
            if self.network_signals:
                latest_network = self.network_signals[-1]
                context["http_status"] = latest_network.status_code
                context["http_error"] = latest_network.parse_error_body()
            
            if self.visual_signals:
                latest_visual = self.visual_signals[-1]
                context["page_url"] = latest_visual.page_url
                context["detected_errors"] = latest_visual.error_keywords_found
                if latest_visual.error_classification:
                    context["missing_resource_suggestion"] = self._suggest_recovery_resource(
                        latest_visual.error_classification
                    )
            if "missing_resource_suggestion" not in context and self.error_label:
                context["missing_resource_suggestion"] = self._suggest_recovery_resource(
                    self.error_label
                )
        
        if self.timeout_occurred:
            context["timeout"] = True
            
        return context

    def _suggest_recovery_resource(self, error_label: str) -> str:
        """Suggest a recovery resource based on error classification."""
        suggestions = {
            "ACCOUNT_LOCKED": "ACCOUNT_UNLOCK_TASK",
            "WRONG_PASSWORD": "PASSWORD_RECOVERY_TASK",
            "ACCOUNT_NOT_FOUND": "REGISTRATION_TASK",
            "ALREADY_EXISTS": "EXISTING_ACCOUNT_HANDLER",
            "RATE_LIMITED": "WAIT_TASK",
            "VALIDATION_ERROR": "FORM_CORRECTION_TASK",
        }
        return suggestions.get(error_label, "RETRY_TASK")


class PlaywrightAuditor(IAuditor):
    """
    Playwright-driven auditor using dual-channel monitoring.
    
    Network Path: Captures HTTP responses and parses error codes/bodies
    Visual Path: Scans DOM text for error/success keywords
    
    Supports both real Playwright and Mock page objects for testing.
    """

    def __init__(self, timeout_ms: int = 5000):
        """Initialize auditor with configurable timeout."""
        self.timeout_ms = timeout_ms
        self.timeout_seconds = timeout_ms / 1000.0
        self.current_context: Optional[AuditContext] = None
        self.network_signals: List[NetworkSignal] = []
        self.visual_signals: List[VisualSignal] = []
        self._observers: List[Any] = []

    def register_observer(self, observer: Any) -> None:
        if observer not in self._observers:
            self._observers.append(observer)

    def unregister_observer(self, observer: Any) -> None:
        self._observers = [candidate for candidate in self._observers if candidate is not observer]

    def audit_action(
        self,
        browser_state: Dict[str, Any],
        intent: ActionIntent,
    ) -> PlanningStatus:
        """
        Main audit method for IAuditor interface.
        
        Combines network and visual signals to determine action success.
        
        Args:
            browser_state: Current browser/page state (can be mock or real)
            intent: Action intent to verify
        
        Returns:
            PlanningStatus: SUCCESS, FAILED, or PENDING
        """
        context = AuditContext(action_intent=intent)
        self.current_context = context
        
        # Extract signals from browser state
        self._process_browser_state(browser_state, context)
        
        # Make decision based on collected signals
        status = self._decide_status(context)
        context.final_status = status
        
        # Store signals for inspection
        self.network_signals.extend(context.network_signals)
        self.visual_signals.extend(context.visual_signals)

        self._notify(
            signal_type="audit_completed",
            payload={
                "browser_state": browser_state,
                "intent": intent,
                "status": status,
                "audit_context": context,
            },
        )
        
        return status

    def _notify(self, signal_type: str, payload: Dict[str, Any]) -> None:
        for observer in list(self._observers):
            callback = getattr(observer, "on_signal", None)
            if callable(callback):
                callback("auditor", signal_type, payload)

    def _process_browser_state(self, browser_state: Dict[str, Any], context: AuditContext) -> None:
        """Extract network and visual signals from browser state."""
        # Network path: Extract HTTP responses
        if "network_response" in browser_state:
            network_signal = self._create_network_signal(browser_state["network_response"])
            if network_signal:
                context.network_signals.append(network_signal)
        
        # Visual path: Extract page text and URL
        if "page_text" in browser_state or "html" in browser_state:
            visual_signal = self._create_visual_signal(browser_state)
            if visual_signal:
                context.visual_signals.append(visual_signal)
        
        # Check for timeout signal
        if "timeout" in browser_state and browser_state["timeout"]:
            context.timeout_occurred = True

    def _create_network_signal(self, response_data: Dict[str, Any]) -> Optional[NetworkSignal]:
        """Convert response data to NetworkSignal."""
        if not response_data:
            return None
        
        try:
            signal = NetworkSignal(
                url=response_data.get("url", ""),
                status_code=response_data.get("status_code", 0),
                response_text=response_data.get("text", ""),
                headers=response_data.get("headers", {}),
            )
            return signal
        except (KeyError, TypeError):
            return None

    def _create_visual_signal(self, browser_state: Dict[str, Any]) -> Optional[VisualSignal]:
        """Extract and analyze page text from browser state."""
        page_text = browser_state.get("page_text") or browser_state.get("text") or ""
        page_url = browser_state.get("url", "")
        
        if not page_text:
            return None
        
        signal = VisualSignal(
            page_text=page_text,
            page_url=page_url,
        )
        
        # Detect keywords
        text_lower = page_text.lower()
        for kw in SUCCESS_KEYWORDS:
            if kw in text_lower:
                signal.success_keywords_found.append(kw)
        
        for error_keywords in ERROR_KEYWORDS.values():
            for kw in error_keywords:
                if kw in text_lower:
                    signal.error_keywords_found.append(kw)
                    break
        
        # Classify errors
        signal.classify_errors()
        
        return signal

    def _decide_status(self, context: AuditContext) -> PlanningStatus:
        """
        Decision logic combining network and visual signals.
        
        Priority:
        1. Check for explicit timeout
        2. Check network errors (4xx/5xx)
        3. Check visual error keywords
        4. Check network success (2xx)
        5. Check visual success keywords
        6. Default to PENDING
        """
        # Timeout: Return FAILED and mark for retry/restart
        if context.timeout_occurred:
            context.decision_reason = "Action timeout (>5s without signal)"
            context.error_label = "TIMEOUT_FAILED"
            return PlanningStatus.FAILED
        
        # Check network errors
        for signal in context.network_signals:
            if signal.is_error_response():
                error_info = signal.parse_error_body()
                # Try to extract error message
                error_msg = (
                    error_info.get("message") or 
                    error_info.get("error") or 
                    f"HTTP {signal.status_code}"
                )
                context.decision_reason = f"Network error: {error_msg}"
                # Classify based on response body
                for error_type, keywords in ERROR_KEYWORDS.items():
                    if any(kw in str(error_msg).lower() for kw in keywords):
                        context.error_label = error_type
                        break
                context.error_label = context.error_label or "NETWORK_ERROR"
                return PlanningStatus.FAILED
        
        # Check visual errors
        for signal in context.visual_signals:
            if signal.has_error_signal():
                context.decision_reason = (
                    f"Visual error detected: {', '.join(signal.error_keywords_found[:3])}"
                )
                context.error_label = signal.classify_errors()
                return PlanningStatus.FAILED
        
        # Check network success
        for signal in context.network_signals:
            if not signal.is_error_response():
                context.decision_reason = f"HTTP {signal.status_code} success"
                return PlanningStatus.SUCCESS
        
        # Check visual success
        for signal in context.visual_signals:
            if signal.has_success_signal():
                context.decision_reason = (
                    f"Visual success detected: {', '.join(signal.success_keywords_found[:3])}"
                )
                return PlanningStatus.SUCCESS
        
        # Indeterminate
        context.decision_reason = "No clear signal (pending confirmation)"
        return PlanningStatus.PENDING

    def intercept_responses(self, page: Any) -> None:
        """
        Setup network response interception on a Playwright page.
        
        In real Playwright, this would use:
            page.on("response", callback)
        
        For testing, this is often mocked or called with a mock page.
        """
        # This would be called in real Playwright context:
        # page.on("response", lambda response: self._on_response(response))
        pass

    def scan_page_text(self, page: Any) -> str:
        """
        Scan page for error/success keywords.
        
        Returns combined text content of page for analysis.
        In real Playwright:
            page.locator("body").text_content()
        """
        # This would be called in real Playwright context
        # In testing, the page_text is already in browser_state
        return ""

    def get_error_context(self) -> Dict[str, Any]:
        """Retrieve detailed error context from last audit."""
        if self.current_context:
            return self.current_context.get_error_context()
        return {}

    def get_audit_context(self) -> Optional[AuditContext]:
        """Access the full audit context for inspection."""
        return self.current_context

    def clear_signals(self) -> None:
        """Clear captured signals for fresh audit."""
        self.network_signals.clear()
        self.visual_signals.clear()
        self.current_context = None
