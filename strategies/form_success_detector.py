"""P51: Form Submission Success Detector — similarity + diff + LLM judgment.

After any form fill + submit, this module:
1. Captures the page structure before and after submission
2. Computes structural similarity (cosine distance on tag vectors)
3. Decision logic:
   - Low similarity (< threshold) → page changed significantly → SUCCESS
   - High similarity (>= threshold) → page didn't change → pause + LLM-judge the diff
4. Logs the entire decision process for audit

Used primarily for login form detection but applicable to any form.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, TYPE_CHECKING

from core.logging import _log

if TYPE_CHECKING:
    pass


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class FormSubmitJudgment:
    """Records the full decision process for a single form submission."""
    timestamp: float
    url: str
    form_type: str              # "login", "register", "generic"
    similarity_score: float
    decision_method: str        # "low_similarity", "llm_judge", "error_detected"
    success: bool
    diff_summary: str           # human-readable diff
    llm_response: Optional[str] = None  # raw LLM reply if consulted
    llm_reasoning: Optional[str] = None  # extracted reasoning
    pre_html_snippet: str = ""  # first 500 chars of pre-HTML (for audit)
    post_html_snippet: str = "" # first 500 chars of post-HTML (for audit)
    url_before: str = ""
    url_after: str = ""
    error_messages: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "timestamp": self.timestamp,
            "url": self.url,
            "form_type": self.form_type,
            "similarity_score": round(self.similarity_score, 4),
            "decision_method": self.decision_method,
            "success": self.success,
            "diff_summary": self.diff_summary,
            "llm_response": self.llm_response,
            "llm_reasoning": self.llm_reasoning,
            "url_before": self.url_before,
            "url_after": self.url_after,
            "error_messages": self.error_messages,
        }


class FormSuccessDetector:
    """Detects form submission success using page similarity + LLM judgment.

    Usage:
        detector = FormSuccessDetector()
        pre_snapshot = detector.capture_pre_submit(page)
        # ... submit the form ...
        judgment = detector.judge_post_submit(page, pre_snapshot, form_type="login")
    """

    # Below this similarity → page changed a lot → form succeeded
    SIMILARITY_THRESHOLD = 0.92
    # Max diff chars to send to LLM
    MAX_DIFF_LEN = 3000
    # All judgments (decision log)
    _history: List[FormSubmitJudgment]

    def __init__(self, similarity_threshold: float = 0.92):
        self.SIMILARITY_THRESHOLD = similarity_threshold
        self._history = []

    # ------------------------------------------------------------------ #
    # Capture
    # ------------------------------------------------------------------ #

    def capture_pre_submit(self, page) -> Dict[str, Any]:
        """Capture page state before form submission.

        Returns a snapshot dict with url, html, vector, visible_text, cookies.
        """
        try:
            url = page.url
            html = page.content()
            visible_text = page.evaluate(
                "() => document.body ? document.body.innerText.substring(0, 5000) : ''"
            )
            # Capture cookies for session change detection
            cookies = {}
            try:
                for c in page.context.cookies():
                    cookies[c["name"]] = c["value"]
            except Exception:
                pass
            return {
                "url": url,
                "html": html,
                "vector": self._extract_vector(html),
                "visible_text": visible_text,
                "cookies": cookies,
                "timestamp": time.time(),
            }
        except Exception as e:
            _log("P51-Detect", f"capture_pre_submit failed: {e}")
            return {"url": "", "html": "", "vector": {}, "visible_text": "",
                    "cookies": {}, "timestamp": time.time()}

    # ------------------------------------------------------------------ #
    # Judge
    # ------------------------------------------------------------------ #

    def judge_post_submit(self, page, pre_snapshot: Dict[str, Any],
                          form_type: str = "generic",
                          session_probe_url: Optional[str] = None) -> FormSubmitJudgment:
        """Judge whether form submission succeeded.

        Decision flow:
        1. Capture post-submit state
        2. Check for error messages → if found, FAILED
        3. Compute similarity
        4. Low similarity or URL changed → SUCCESS (page changed significantly)
        5. High similarity → check cookie changes (session cookie value changed → SUCCESS)
        6. High similarity + no cookie change → try session_probe_url if provided
        7. Still ambiguous → call LLM with diff to determine
        """
        # Capture post state
        try:
            post_url = page.url
            post_html = page.content()
            post_text = page.evaluate(
                "() => document.body ? document.body.innerText.substring(0, 5000) : ''"
            )
        except Exception as e:
            _log("P51-Detect", f"Post-submit capture failed: {e}")
            j = FormSubmitJudgment(
                timestamp=time.time(), url=pre_snapshot.get("url", ""),
                form_type=form_type, similarity_score=1.0,
                decision_method="capture_failed", success=False,
                diff_summary=f"Post-submit capture failed: {e}",
                url_before=pre_snapshot.get("url", ""), url_after="",
            )
            self._history.append(j)
            return j

        pre_url = pre_snapshot.get("url", "")
        pre_html = pre_snapshot.get("html", "")
        pre_text = pre_snapshot.get("visible_text", "")
        pre_vec = pre_snapshot.get("vector", {})
        pre_cookies = pre_snapshot.get("cookies", {})
        post_vec = self._extract_vector(post_html)

        # Capture post cookies
        post_cookies = {}
        try:
            for c in page.context.cookies():
                post_cookies[c["name"]] = c["value"]
        except Exception:
            pass

        # Step 1: Check for error messages
        errors = self._scan_errors(page)
        if errors:
            # Authoritative override: a submit that navigates OFF the submitted
            # page onto a different, non-login page is a success regardless of any
            # banner text — a real failure keeps you on the same form. Bootstrap
            # success alerts also carry role="alert", so a greeting like
            # "Welcome back!" can be mis-scanned as an error and trap the agent in
            # an endless re-login loop. The URL move is the definitive signal.
            _post_norm = self._normalize_url(post_url)
            _pre_norm = self._normalize_url(pre_url)
            if _post_norm != _pre_norm and "login" not in _post_norm.lower():
                _log("P51-Decision",
                     f"Ignoring scanned banner(s) {errors} — submit navigated "
                     f"{pre_url} → {post_url} (URL move overrides error scan)")
                errors = []
        if errors:
            j = FormSubmitJudgment(
                timestamp=time.time(), url=pre_url, form_type=form_type,
                similarity_score=1.0, decision_method="error_detected",
                success=False,
                diff_summary=f"Error messages detected: {'; '.join(errors)}",
                url_before=pre_url, url_after=post_url,
                error_messages=errors,
                pre_html_snippet=pre_html[:500],
                post_html_snippet=post_html[:500],
            )
            self._history.append(j)
            self._log_judgment(j)
            return j

        # Step 2: Compute similarity
        similarity = self._cosine_similarity(pre_vec, post_vec)

        # Step 3: URL change check (strong success signal)
        url_changed = self._normalize_url(pre_url) != self._normalize_url(post_url)

        # Step 4: Generate diff
        diff_text = self._generate_diff(pre_text, post_text)

        # Step 5: Decision
        if similarity < self.SIMILARITY_THRESHOLD or url_changed:
            # Page changed significantly → SUCCESS
            method = "low_similarity"
            if url_changed:
                method = "url_changed"
            j = FormSubmitJudgment(
                timestamp=time.time(), url=pre_url, form_type=form_type,
                similarity_score=similarity, decision_method=method,
                success=True,
                diff_summary=diff_text[:1000],
                url_before=pre_url, url_after=post_url,
                pre_html_snippet=pre_html[:500],
                post_html_snippet=post_html[:500],
            )
            self._history.append(j)
            self._log_judgment(j)
            return j

        # Step 5b: Cookie change detection (for login forms that don't redirect)
        session_cookie_changed = self._detect_session_cookie_change(pre_cookies, post_cookies)
        if session_cookie_changed and form_type == "login":
            _log("P51-Detect", f"Session cookie changed after login submit — checking via probe")
            # Cookie change alone isn't definitive (Laravel always refreshes session).
            # Use session_probe_url if available to confirm.
            if session_probe_url:
                probe_success = self._probe_session(page, session_probe_url, pre_url)
                if probe_success is not None:
                    method = "session_probe"
                    j = FormSubmitJudgment(
                        timestamp=time.time(), url=pre_url, form_type=form_type,
                        similarity_score=similarity, decision_method=method,
                        success=probe_success,
                        diff_summary=diff_text[:1000] if diff_text else "Page identical; session probe used",
                        url_before=pre_url, url_after=post_url,
                        pre_html_snippet=pre_html[:500],
                        post_html_snippet=post_html[:500],
                    )
                    self._history.append(j)
                    self._log_judgment(j)
                    return j

        # High similarity — need LLM to judge the diff
        _log("P51-Detect", f"High similarity ({similarity:.3f}) — consulting LLM for diff judgment")
        llm_result = self._llm_judge_diff(pre_url, post_url, diff_text, form_type, errors)

        # If LLM unavailable and we have session_probe_url, use it as fallback
        if llm_result.get("reasoning", "").startswith("LLM unavailable") and session_probe_url:
            probe_success = self._probe_session(page, session_probe_url, pre_url)
            if probe_success is not None:
                j = FormSubmitJudgment(
                    timestamp=time.time(), url=pre_url, form_type=form_type,
                    similarity_score=similarity, decision_method="session_probe_fallback",
                    success=probe_success,
                    diff_summary=diff_text[:1000] if diff_text else "LLM unavailable; session probe used",
                    llm_response=llm_result.get("raw_response", ""),
                    llm_reasoning=f"LLM unavailable; probed {session_probe_url} → {'accessible' if probe_success else 'redirected back'}",
                    url_before=pre_url, url_after=post_url,
                    pre_html_snippet=pre_html[:500],
                    post_html_snippet=post_html[:500],
                )
                self._history.append(j)
                self._log_judgment(j)
                return j

        j = FormSubmitJudgment(
            timestamp=time.time(), url=pre_url, form_type=form_type,
            similarity_score=similarity, decision_method="llm_judge",
            success=llm_result["success"],
            diff_summary=diff_text[:1000],
            llm_response=llm_result.get("raw_response", ""),
            llm_reasoning=llm_result.get("reasoning", ""),
            url_before=pre_url, url_after=post_url,
            pre_html_snippet=pre_html[:500],
            post_html_snippet=post_html[:500],
        )
        self._history.append(j)
        self._log_judgment(j)
        return j

    # ------------------------------------------------------------------ #
    # Internal helpers
    # ------------------------------------------------------------------ #

    def _extract_vector(self, html: str) -> Dict[str, int]:
        """Extract structural feature vector from HTML (same approach as PageSimilarityTracker)."""
        vec: Dict[str, int] = {}
        html_lower = html.lower()
        for tag in ["form", "input", "select", "textarea", "button", "a",
                     "table", "tr", "td", "th", "nav", "header", "footer",
                     "div", "section", "article", "h1", "h2", "h3", "ul", "li",
                     "alert", "error", "success", "modal", "dialog"]:
            count = html_lower.count(f"<{tag}")
            if count > 0:
                vec[f"tag_{tag}"] = count
        for itype in ["text", "email", "password", "hidden", "submit",
                       "checkbox", "radio", "file"]:
            count = len(re.findall(rf'type=["\']?{itype}', html, re.IGNORECASE))
            if count > 0:
                vec[f"input_{itype}"] = count
        vec["links"] = html_lower.count("<a ")
        vec["forms"] = html_lower.count("<form")
        return vec

    def _cosine_similarity(self, a: Dict[str, int], b: Dict[str, int]) -> float:
        """Cosine similarity between two sparse vectors."""
        all_keys = set(a.keys()) | set(b.keys())
        if not all_keys:
            return 1.0  # both empty → same
        dot = sum(a.get(k, 0) * b.get(k, 0) for k in all_keys)
        mag_a = sum(v * v for v in a.values()) ** 0.5
        mag_b = sum(v * v for v in b.values()) ** 0.5
        if mag_a == 0 or mag_b == 0:
            return 0.0
        return dot / (mag_a * mag_b)

    def _normalize_url(self, url: str) -> str:
        """Normalize URL for comparison (strip fragment, trailing slash)."""
        from urllib.parse import urlparse, urlunparse
        p = urlparse(url)
        path = p.path.rstrip("/") or "/"
        return urlunparse((p.scheme, p.netloc, path, p.params, p.query, ""))

    def _generate_diff(self, pre_text: str, post_text: str) -> str:
        """Generate a unified diff between pre and post visible text."""
        pre_lines = pre_text.splitlines()
        post_lines = post_text.splitlines()
        diff = difflib.unified_diff(
            pre_lines, post_lines,
            fromfile="before_submit", tofile="after_submit",
            lineterm="", n=2,
        )
        return "\n".join(list(diff)[:100])  # cap at 100 lines

    def _scan_errors(self, page) -> List[str]:
        """Scan page for visible error messages."""
        errors = []
        selectors = [
            ".alert-danger", ".error", ".alert-error", ".login-error",
            ".text-danger", "[role='alert']", ".notification-error",
            ".form-error", ".invalid-feedback", ".has-error .help-block",
            ".validation-error", ".field-error",
        ]
        # Positive/neutral variants that carry role="alert" or .alert too
        # (Bootstrap etc.) — these are NOT errors and must not be scanned as such.
        _positive_markers = (
            "alert-success", "alert-info", "alert-warning", "alert-primary",
            "text-success", "text-info", "is-valid", "notification-success",
            "toast-success",
        )
        for sel in selectors:
            try:
                els = page.query_selector_all(sel)
                for el in els:
                    if el.is_visible():
                        cls = (el.get_attribute("class") or "").lower()
                        if any(m in cls for m in _positive_markers):
                            continue  # success/info banner, not an error
                        text = (el.text_content() or "").strip()
                        if text and len(text) > 3:
                            errors.append(text[:200])
            except Exception:
                continue
        return errors

    def _detect_session_cookie_change(self, pre_cookies: Dict[str, str],
                                       post_cookies: Dict[str, str]) -> bool:
        """Detect if any session-related cookie value changed after submit."""
        session_patterns = ["session", "sess", "token", "auth", "jwt", "sid"]
        for name, value in post_cookies.items():
            name_lower = name.lower()
            # Check if it's a session-like cookie
            is_session = any(p in name_lower for p in session_patterns)
            if is_session:
                old_val = pre_cookies.get(name)
                if old_val is None or old_val != value:
                    _log("P51-Cookie", f"Session cookie '{name}' changed")
                    return True
        # Also check for any new cookies that weren't there before
        new_cookies = set(post_cookies.keys()) - set(pre_cookies.keys())
        if new_cookies:
            _log("P51-Cookie", f"New cookies appeared: {new_cookies}")
            return True
        return False

    def _probe_session(self, page, probe_url: str, login_url: str) -> Optional[bool]:
        """Navigate to a protected URL to verify if session was established.

        Returns True if we stay on the probe URL (authenticated),
        False if redirected back to login, None if inconclusive.
        """
        try:
            _log("P51-Probe", f"Probing session via {probe_url}")
            page.goto(probe_url, wait_until="networkidle", timeout=10000)
            time.sleep(0.5)
            current_url = page.url
            # Normalize for comparison
            norm_current = self._normalize_url(current_url)
            norm_login = self._normalize_url(login_url)
            norm_probe = self._normalize_url(probe_url)

            if norm_current == norm_login:
                # Redirected back to login → not authenticated
                _log("P51-Probe", f"Redirected to login → FAIL")
                return False
            elif norm_current == norm_probe or norm_current.startswith(norm_probe):
                # Stayed on probe URL → authenticated
                _log("P51-Probe", f"Stayed on {probe_url} → SUCCESS")
                return True
            else:
                # Went somewhere else — could be dashboard redirect
                _log("P51-Probe", f"Navigated to {current_url} (not login) → SUCCESS")
                return True
        except Exception as e:
            _log("P51-Probe", f"Session probe failed: {e}")
            return None

    def _llm_judge_diff(self, pre_url: str, post_url: str,
                        diff_text: str, form_type: str,
                        errors: List[str]) -> Dict[str, Any]:
        """Call LLM to judge whether a form submission succeeded based on the diff."""
        try:
            from core.llm_service import _build_backend
            backend = _build_backend()
        except Exception as e:
            _log("P51-LLM", f"Cannot build LLM backend: {e}")
            return {"success": False, "reasoning": f"LLM unavailable: {e}", "raw_response": ""}

        system_prompt = (
            "You are a web testing expert. You analyzed a form submission by comparing "
            "the page before and after clicking submit. The page structure is very similar "
            "(high cosine similarity), so the change is subtle. "
            "Based on the diff of visible text, determine if the form submission SUCCEEDED or FAILED.\n\n"
            "Rules:\n"
            "- If you see error messages (e.g. 'invalid credentials', 'field is required', "
            "'incorrect password') → FAILED\n"
            "- If the page shows a dashboard, welcome message, or different content → SUCCEEDED\n"
            "- If the page is essentially identical (same form, same fields) → FAILED\n"
            "- If you see a success toast or redirect indication → SUCCEEDED\n\n"
            "Reply in JSON: {\"success\": true/false, \"reasoning\": \"brief explanation\"}"
        )

        user_prompt = (
            f"Form type: {form_type}\n"
            f"URL before: {pre_url}\n"
            f"URL after: {post_url}\n"
            f"Error messages found: {errors if errors else 'none'}\n\n"
            f"Text diff (before vs after):\n{diff_text[:self.MAX_DIFF_LEN]}"
        )

        try:
            raw = backend.chat(system_prompt, user_prompt, temperature=0.1, max_tokens=256)
            _log("P51-LLM", f"LLM response: {raw[:300]}")

            # Parse JSON from response
            result = self._parse_llm_json(raw)
            result["raw_response"] = raw
            return result
        except Exception as e:
            _log("P51-LLM", f"LLM call failed: {e}")
            return {"success": False, "reasoning": f"LLM error: {e}", "raw_response": ""}

    def _parse_llm_json(self, raw: str) -> Dict[str, Any]:
        """Extract JSON from LLM response."""
        # Try direct parse
        try:
            return json.loads(raw)
        except Exception:
            pass
        # Try extracting from code block
        m = re.search(r'```(?:json)?\s*\n?(.*?)```', raw, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(1))
            except Exception:
                pass
        # Try finding { ... }
        m = re.search(r'\{[^}]+\}', raw, re.DOTALL)
        if m:
            try:
                return json.loads(m.group(0))
            except Exception:
                pass
        # Fallback: look for keywords
        low = raw.lower()
        if "succeeded" in low or '"success": true' in low or '"success":true' in low:
            return {"success": True, "reasoning": raw[:200]}
        return {"success": False, "reasoning": raw[:200]}

    # ------------------------------------------------------------------ #
    # Logging & reporting
    # ------------------------------------------------------------------ #

    def _log_judgment(self, j: FormSubmitJudgment) -> None:
        """Log judgment details for debugging."""
        icon = "✓" if j.success else "✗"
        _log("P51-Decision",
             f"{icon} form={j.form_type} | sim={j.similarity_score:.3f} | "
             f"method={j.decision_method} | success={j.success}")
        if j.url_before != j.url_after:
            _log("P51-Decision", f"  URL: {j.url_before} → {j.url_after}")
        if j.llm_reasoning:
            _log("P51-Decision", f"  LLM: {j.llm_reasoning[:200]}")
        if j.error_messages:
            _log("P51-Decision", f"  Errors: {j.error_messages[:3]}")
        if j.diff_summary:
            # Log first 3 diff lines
            lines = j.diff_summary.split("\n")
            for line in lines[:5]:
                if line.startswith("+") or line.startswith("-"):
                    _log("P51-Diff", f"  {line[:120]}")

    def get_history(self) -> List[Dict[str, Any]]:
        """Return all judgments as serializable dicts."""
        return [j.to_dict() for j in self._history]

    def save_history(self, path: str) -> None:
        """Save judgment history to a JSON file."""
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        with open(path, "w") as f:
            json.dump(self.get_history(), f, indent=2, ensure_ascii=False)
        _log("P51-Detect", f"Saved {len(self._history)} judgments to {path}")

    @property
    def success_count(self) -> int:
        return sum(1 for j in self._history if j.success)

    @property
    def failure_count(self) -> int:
        return sum(1 for j in self._history if not j.success)
