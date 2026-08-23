"""Page Perception — observe a page and produce structured understanding.

Pure observation: no actions, no side-effects.
The reasoning layer reads Perception and decides what to do.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional


class PageType(str, Enum):
    LOGIN_FORM = "LOGIN_FORM"
    REGISTER_FORM = "REGISTER_FORM"
    DASHBOARD = "DASHBOARD"
    ERROR_PAGE = "ERROR_PAGE"
    GENERIC_FORM = "GENERIC_FORM"
    CONTENT_PAGE = "CONTENT_PAGE"
    UNKNOWN = "UNKNOWN"


@dataclass
class FormField:
    selector: str
    field_type: str  # text, email, password, submit, button, …
    name: str = ""
    placeholder: str = ""
    label: str = ""
    semantic_role: str = "UNKNOWN"  # ACCOUNT, PASSWORD, SUBMIT, NAME, …
    options: List[str] = field(default_factory=list)  # <option> values for select
    code_editor: str = ""  # "ace" or "codemirror" if backed by a code editor overlay


@dataclass
class PageLink:
    href: str
    text: str
    role: str = "navigation"  # login, register, forgot_password, navigation


@dataclass
class ErrorSignal:
    message: str
    error_type: str  # wrong_credentials, account_not_found, …


@dataclass
class Perception:
    url: str = ""
    title: str = ""
    page_type: PageType = PageType.UNKNOWN
    form_fields: List[FormField] = field(default_factory=list)
    error_signals: List[ErrorSignal] = field(default_factory=list)
    success_signals: List[str] = field(default_factory=list)
    links: List[PageLink] = field(default_factory=list)
    raw_text: str = ""

    @property
    def has_login_form(self) -> bool:
        return self.page_type == PageType.LOGIN_FORM

    @property
    def has_register_form(self) -> bool:
        return self.page_type == PageType.REGISTER_FORM

    @property
    def has_errors(self) -> bool:
        return len(self.error_signals) > 0

    @property
    def is_success(self) -> bool:
        return len(self.success_signals) > 0 and not self.has_errors

    @property
    def register_link(self) -> Optional[PageLink]:
        return next((link for link in self.links if link.role == "register"), None)

    @property
    def login_link(self) -> Optional[PageLink]:
        return next((link for link in self.links if link.role == "login"), None)


# ---------------------------------------------------------------------------
# Perceptor
# ---------------------------------------------------------------------------

class PagePerceptor:
    """Reads browser_state dict → structured Perception."""

    _ERROR_PATTERNS: Dict[str, List[str]] = {
        "wrong_credentials": [
            "incorrect credentials", "incorrect password", "invalid password",
            "wrong password", "invalid credentials", "authentication failed",
        ],
        "account_not_found": [
            "not found", "does not exist", "no account", "user not",
            "account not", "unknown user", "unknown email",
        ],
        "account_locked": [
            "account locked", "account disabled", "account suspended",
            "account frozen", "account has been locked",
            "account has been disabled", "account has been suspended",
        ],
        "already_exists": [
            "already exists", "already registered", "already in use",
            "duplicate entry",
        ],
        "rate_limited": [
            "rate limit", "too many", "try again later", "throttle",
        ],
        "validation": [
            "required field", "invalid format", "must be at least",
            "too short", "too long", "does not match",
            "is required", "cannot be blank", "cannot be empty",
            "please fill", "please enter", "please provide",
            "this field is required", "field is required",
            "must not be empty", "must contain",
            "invalid email", "invalid value", "invalid input",
            "errors prohibited", "error creating", "error updating",
            "error saving", "errors saving",
            "please correct", "fix the following",
        ],
    }

    _SUCCESS_KEYWORDS = [
        "welcome back", "dashboard", "logged in", "signed in",
        "my account", "my profile",
    ]

    _REGISTER_LINK_HINTS = [
        "register", "sign up", "signup", "create account", "join",
        "register new",
    ]
    _LOGIN_LINK_HINTS = ["login", "log in", "sign in", "signin"]

    # Regex to strip script/style content (error patterns in JS/CSS produce false positives)
    _SCRIPT_STYLE_RE = re.compile(
        r"<(script|style)\b[^>]*>.*?</\1>", re.IGNORECASE | re.DOTALL
    )
    _DEBUG_NOISE_TEXT_RE = re.compile(
        r"(phpdebugbar|sf-dump|sf-toolbar|root\.insertBefore\(search|SearchState\(\)|debugbar)",
        re.IGNORECASE,
    )
    _NON_HTTP_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.\-]*:")

    # ---- public ----

    def perceive(self, browser_state: Dict[str, Any]) -> Perception:
        url = str(browser_state.get("url") or "")
        title = str(browser_state.get("title") or "")
        raw_html = str(browser_state.get("html") or "")
        text_lower = raw_html.lower()

        perception = Perception(url=url, title=title, raw_text=text_lower)

        perception.form_fields = self._extract_form_fields(raw_html)
        perception.links = self._extract_links(raw_html)

        # Strip <script>/<style> blocks before error scanning to avoid
        # false positives from JS/CSS content (e.g. phpdebugbar sf-dump).
        _clean_text = self._SCRIPT_STYLE_RE.sub("", text_lower)

        for error_type, patterns in self._ERROR_PATTERNS.items():
            for pattern in patterns:
                if pattern in _clean_text:
                    perception.error_signals.append(
                        ErrorSignal(message=pattern, error_type=error_type)
                    )
                    break

        for keyword in self._SUCCESS_KEYWORDS:
            if keyword in text_lower:
                perception.success_signals.append(keyword)

        perception.page_type = self._classify_page(perception)
        return perception

    @classmethod
    def _is_noise_text(cls, text: str) -> bool:
        txt = str(text or "").strip()
        if not txt:
            return False
        if len(txt) > 240:
            return True
        return bool(cls._DEBUG_NOISE_TEXT_RE.search(txt))

    # "#/admin/exports" is a route; "#section" is a jump within this page. The
    # two used to be rejected together, which cost nothing on a path-routed app
    # and cost everything on a hash-routed one: in gadael every in-app link is
    # "#/..." , so perception.links came back empty for the entire application.
    _HASH_ROUTE_RE = re.compile(r"^#!?/")

    @classmethod
    def _is_navigable_href(cls, href: str) -> bool:
        raw = str(href or "").strip()
        if not raw or raw.startswith("javascript:"):
            return False
        if raw.startswith("#") and not cls._HASH_ROUTE_RE.match(raw):
            return False
        if cls._NON_HTTP_SCHEME_RE.match(raw) and not raw.startswith(("http://", "https://")):
            return False
        return True

    # ---- field extraction (regex, no external deps) ----

    _ATTR_RE = re.compile(r'([\w-]+)\s*=\s*["\']([^"\']*)["\']', re.IGNORECASE)
    _INPUT_RE = re.compile(r"<input\b([^>]*)/?>", re.IGNORECASE)
    _BUTTON_RE = re.compile(
        r"<button\b([^>]*)>(.*?)</button>", re.IGNORECASE | re.DOTALL
    )
    _LINK_RE = re.compile(r"<a\b([^>]*)>(.*?)</a>", re.IGNORECASE | re.DOTALL)
    _TEXTAREA_RE = re.compile(
        r"<textarea\b([^>]*)>(.*?)</textarea>", re.IGNORECASE | re.DOTALL
    )
    _SELECT_RE = re.compile(
        r"<select\b([^>]*)>(.*?)</select>", re.IGNORECASE | re.DOTALL
    )
    _OPTION_RE = re.compile(
        r'<option\b[^>]*value\s*=\s*["\']([^"\']*)["\'][^>]*>(.*?)</option>',
        re.IGNORECASE | re.DOTALL,
    )

    def _parse_attrs(self, attr_str: str) -> Dict[str, str]:
        return {m.group(1).lower(): m.group(2) for m in self._ATTR_RE.finditer(attr_str)}

    def _extract_form_fields(self, html: str) -> List[FormField]:
        fields: List[FormField] = []

        for m in self._INPUT_RE.finditer(html):
            a = self._parse_attrs(m.group(1))
            ft = a.get("type", "text").lower()
            if ft in ("hidden", "csrf"):
                continue
            name = a.get("name", "")
            id_attr = a.get("id", "")
            placeholder = a.get("placeholder", "")
            selector = f"#{id_attr}" if id_attr else (f'input[name="{name}"]' if name else "")
            if not selector:
                continue
            fields.append(FormField(
                selector=selector,
                field_type=ft,
                name=name,
                placeholder=placeholder,
                label=a.get("aria-label", ""),
                semantic_role=self._classify_field(ft, name, id_attr, placeholder, a.get("aria-label", "")),
            ))

        for m in self._BUTTON_RE.finditer(html):
            a = self._parse_attrs(m.group(1))
            text = re.sub(r"<[^>]+>", "", m.group(2)).strip()
            if self._is_noise_text(text):
                continue
            id_attr = a.get("id", "")
            name_attr = a.get("name", "")
            btn_type = a.get("type", "button").lower()
            # Build selector with multiple fallback strategies
            if id_attr:
                selector = f"#{id_attr}"
            elif name_attr:
                selector = f'button[name="{name_attr}"]'
            elif btn_type:
                selector = f'button[type="{btn_type}"]'
            else:
                selector = ""
            if not selector:
                continue
            fields.append(FormField(
                selector=selector,
                field_type=btn_type,
                name=text,
                semantic_role="SUBMIT",
            ))

        # <textarea>
        for m in self._TEXTAREA_RE.finditer(html):
            a = self._parse_attrs(m.group(1))
            name = a.get("name", "")
            id_attr = a.get("id", "")
            placeholder = a.get("placeholder", "")
            selector = f"#{id_attr}" if id_attr else (f'textarea[name="{name}"]' if name else "")
            if not selector:
                continue
            fields.append(FormField(
                selector=selector,
                field_type="textarea",
                name=name,
                placeholder=placeholder,
                label=a.get("aria-label", ""),
                semantic_role=self._classify_field("textarea", name, id_attr, placeholder, a.get("aria-label", "")),
            ))

        # <select>
        for m in self._SELECT_RE.finditer(html):
            a = self._parse_attrs(m.group(1))
            name = a.get("name", "")
            id_attr = a.get("id", "")
            selector = f"#{id_attr}" if id_attr else (f'select[name="{name}"]' if name else "")
            if not selector:
                continue
            # Extract <option> values from the select body
            select_body = m.group(2)
            opt_values = []
            for om in self._OPTION_RE.finditer(select_body):
                val = om.group(1).strip()
                if val:  # skip empty-value placeholder options
                    opt_values.append(val)
            fields.append(FormField(
                selector=selector,
                field_type="select",
                name=name,
                label=a.get("aria-label", ""),
                semantic_role=self._classify_field("select", name, id_attr, "", a.get("aria-label", "")),
                options=opt_values,
            ))

        return fields

    def _extract_links(self, html: str) -> List[PageLink]:
        links: List[PageLink] = []
        for m in self._LINK_RE.finditer(html):
            a = self._parse_attrs(m.group(1))
            href = a.get("href", "")
            text = re.sub(r"<[^>]+>", "", m.group(2)).strip()
            if not self._is_navigable_href(href):
                continue
            if self._is_noise_text(text):
                continue
            combined = f"{href} {text}".lower()
            role = "navigation"
            if any(h in combined for h in self._REGISTER_LINK_HINTS):
                role = "register"
            elif any(h in combined for h in self._LOGIN_LINK_HINTS):
                role = "login"
            elif "forgot" in combined or "reset" in combined:
                role = "forgot_password"
            links.append(PageLink(href=href, text=text, role=role))
        return links

    # ---- classification helpers ----

    @staticmethod
    def _classify_field(field_type: str, name: str, id_attr: str, placeholder: str, label: str = "") -> str:
        combined = f"{field_type} {name} {id_attr} {placeholder} {label}".lower()
        # Confirm password must be checked before generic password
        if ("confirm" in combined or "repeat" in combined or "retype" in combined) and (
                "password" in combined or "pass" in combined or field_type == "password"):
            return "CONFIRM_PASSWORD"
        if field_type == "password" or "password" in combined or "pass" in combined:
            return "PASSWORD"
        # --- EMAIL vs USERNAME de-ambiguation ---
        # type="email" or explicit email hints → EMAIL
        if field_type == "email" or "email" in combined or "e-mail" in combined:
            return "EMAIL"
        # Text fields with user/account/login hints → USERNAME
        if ("user" in combined or "account" in combined
                or "login" in combined or "nick" in combined):
            return "USERNAME"
        if field_type == "submit":
            return "SUBMIT"
        # Buttons disguised as input[type=button]
        if field_type == "button":
            return "SUBMIT"
        # Date fields — check before NAME to avoid false positives on "name"
        if field_type == "date" or "date" in combined:
            if "start" in combined or "from" in combined or "begin" in combined:
                return "START_DATE"
            if "end" in combined or "to" in combined or "until" in combined:
                return "END_DATE"
            return "DATE"
        if "name" in combined and "user" not in combined:
            return "NAME"
        if "company" in combined or "org" in combined:
            return "COMPANY"
        if "phone" in combined or "tel" in combined:
            return "PHONE"
        if "reason" in combined or ("type" in combined and field_type == "select"):
            return "REASON"
        if "description" in combined or "detail" in combined or "note" in combined or "message" in combined:
            return "DESCRIPTION"
        if "comment" in combined or "remark" in combined:
            return "COMMENT"
        if field_type == "number" or "amount" in combined or "quantity" in combined:
            return "NUMBER"
        # Search/query/filter fields
        if "search" in combined or "query" in combined or "keyword" in combined or "搜尋" in combined:
            return "SEARCH_QUERY"
        # Title/subject/topic fields
        if "title" in combined or "subject" in combined or "topic" in combined or "heading" in combined:
            return "TITLE"
        # Tags/labels fields
        if "tags" in combined or "tag " in combined:
            return "DESCRIPTION"
        # URL/link/path fields
        if "url" in combined or "link" in combined or "href" in combined or "src" in combined or "endpoint" in combined or "homepage" in combined or "route" in combined or "website" in combined:
            return "URL_FIELD"
        # Domain/hostname fields
        if any(w in combined for w in ("domain", "hostname", "subdomain", "fqdn", ".com", ".org", "origin")):
            return "URL_FIELD"
        # Date/birthday fields
        if any(w in combined for w in ("birthday", "birth", "dob", "dateofbirth")):
            return "DATE"
        # Location/address fields
        if any(w in combined for w in ("location", "address", "city", "country", "region", "zipcode", "postal")):
            return "DESCRIPTION"
        # Numeric config fields (lengths, limits, sizes, ports, thresholds, etc.)
        if any(w in combined for w in (
            "length", "size", "count", "limit", "max", "min",
            "delay", "timeout", "threshold", "interval", "duration",
            "height", "width", "ratio", "port", "level", "score",
            "weight", "priority", "attempts", "age", "days",
            "cutoff", "offset", "capacity", "batch", "uid", "gid",
            "index", "position", "rank", "step", "page",
            "num", "replies",
        )):
            return "NUMBER"
        # File extension / MIME patterns
        if "extension" in combined or "mimetype" in combined or "filetype" in combined:
            return "DESCRIPTION"
        # Admin config fields (CORS, consent, maintenance, etc.)
        if any(w in combined for w in (
            "consent", "dismiss", "maintenance", "powered", "method",
            "credential", "access-control", "status",
        )):
            return "DESCRIPTION"
        # Code/CSS/HTML/JS content fields
        if any(w in combined for w in (
            "code", "script", "css", "html", "header", "footer",
            "template", "snippet", "markup", "custom",
        )):
            return "CODE_CONTENT"
        # Color fields
        if "color" in combined or "colour" in combined:
            return "COLOR"
        # Image/avatar/icon URL fields
        if any(w in combined for w in ("image", "avatar", "icon", "logo", "thumb", "photo")):
            return "IMAGE_URL"
        # Class/style fields
        if "class" in combined and "css" not in combined:
            return "CSS_CLASS"
        # Sort/order/filter fields (common in admin panels)
        if any(w in combined for w in ("sort", "order", "filter", "group", "arrange")):
            return "SELECT"
        if field_type == "select":
            return "SELECT"
        # Toggle/checkbox/radio fields
        if field_type in ("checkbox", "radio"):
            return "TOGGLE"
        if field_type == "textarea":
            return "DESCRIPTION"
        return "UNKNOWN"

    @staticmethod
    def is_browser_error_url(url: str) -> bool:
        """Detect browser-internal error pages (chrome-error, about:neterror, etc.)."""
        if not url:
            return False
        _lower = url.lower()
        return (
            _lower.startswith("chrome-error://")
            or _lower.startswith("chrome://network-error")
            or _lower.startswith("about:neterror")
            or _lower == "about:blank"
        )

    # Application-level error page indicators (compiled once at class load)
    _APP_ERROR_TITLE_RE = re.compile(
        r"\b(?:500|404|403|502|503)\b.*(?:error|not\s*found|forbidden|bad\s*gateway|unavailable)"
        r"|(?:internal\s+server\s+error|page\s+not\s+found|server\s+error)",
        re.IGNORECASE,
    )
    _APP_ERROR_BODY_RE = re.compile(
        r"(?:"
        # HTTP status banners
        r"(?:500|404|403|502|503)\s+(?:Internal\s+Server\s+Error|Not\s+Found|Forbidden|Bad\s+Gateway|Service\s+Unavailable)"
        r"|Error:\s+.{5,120}"  # generic "Error: <message>"
        r"|Cannot\s+read\s+propert"  # common Node.js runtime error
        r"|TypeError:|ReferenceError:|SyntaxError:"  # JS runtime errors
        r"|at\s+[\w./]+:\d+"  # stack trace line  "at /app/foo.js:42"
        r"|Traceback\s+\(most\s+recent"  # Python stack trace
        r")",
        re.IGNORECASE,
    )

    @staticmethod
    def is_app_error_page(title: str, raw_text: str) -> bool:
        """Detect application-level error pages (404, 500, template crashes)."""
        if PagePerceptor._APP_ERROR_TITLE_RE.search(title or ""):
            return True
        # Only check first 2000 chars of body to avoid false positives in
        # long content pages that happen to mention "error" in normal text.
        snippet = (raw_text or "")[:2000]
        if PagePerceptor._APP_ERROR_BODY_RE.search(snippet):
            # Require at least one strong signal: short body (error pages are
            # usually terse) or no form fields would have been detected.
            if len(raw_text or "") < 3000:
                return True
        return False

    def _classify_page(self, p: Perception) -> PageType:
        # Browser error pages (AUT crashed / network error)
        if self.is_browser_error_url(p.url):
            return PageType.ERROR_PAGE

        # Application-level error pages (404, 500, template crashes, etc.)
        if self.is_app_error_page(p.title, p.raw_text):
            return PageType.ERROR_PAGE

        _ACCOUNT_ROLES = {"ACCOUNT", "EMAIL", "USERNAME"}
        has_account = any(f.semantic_role in _ACCOUNT_ROLES for f in p.form_fields)
        has_password = any(f.semantic_role == "PASSWORD" for f in p.form_fields)

        if p.success_signals and not has_account:
            return PageType.DASHBOARD

        if has_account and has_password:
            url_lower = p.url.lower()
            title_lower = p.title.lower()
            if any(h in url_lower or h in title_lower for h in self._REGISTER_LINK_HINTS):
                return PageType.REGISTER_FORM
            has_name = any(f.semantic_role == "NAME" for f in p.form_fields)
            has_confirm = any(f.semantic_role == "CONFIRM_PASSWORD" for f in p.form_fields)
            if has_name or has_confirm:
                return PageType.REGISTER_FORM
            return PageType.LOGIN_FORM

        if any(
            f.field_type not in ("button", "submit", "hidden")
            for f in p.form_fields
        ):
            return PageType.GENERIC_FORM

        return PageType.CONTENT_PAGE if p.raw_text.strip() else PageType.UNKNOWN

    # ---- Live DOM discovery: all visible form fields ----

    _LIVE_FORM_FIELDS_JS = """() => {
        const fields = [];
        const seen = new Set();
        const counts = {};
        function uniqueSel(base) {
            if (!counts[base]) counts[base] = 0;
            counts[base]++;
            return counts[base] === 1 ? base : null;
        }
        function isVisible(el) {
            if (!el) return false;
            const s = window.getComputedStyle(el);
            if (s.display === 'none' || s.visibility === 'hidden') return false;
            if (el.offsetParent === null && el.type !== 'hidden') return false;
            const r = el.getBoundingClientRect();
            return r.width > 0 && r.height > 0;
        }
        function isRichTextEditorInternal(el) {
            // Filter out internal elements of rich text editors (Summernote,
            // TinyMCE, CKEditor, Quill, etc.) — these are toolbar/dialog
            // inputs not meant for form-filling.
            const id = el.id || '';
            const cls = el.className || '';
            const name = el.name || '';
            // Summernote: color pickers, note-dialog-*, note-codable
            if (/^(backColorPicker|foreColorPicker|note-dialog-)/.test(id)) return true;
            if (cls && typeof cls === 'string' && /\bnote-codable\b/.test(cls)) return true;
            // Check ancestors for editor containers
            const editorAncestor = el.closest(
                '.note-editor, .note-popover, .note-dialog, '
                + '.mce-container, .mce-panel, .tox-dialog, .tox-toolbar, '
                + '.ck-editor__top, .ck-body-wrapper, .ck-balloon-panel, '
                + '.ql-toolbar, .ql-tooltip, '
                + '.phpdebugbar, .phpdebugbar-widgets'
            );
            if (editorAncestor) return true;
            // PHP Debug bar elements
            if (/^phpdebugbar/.test(id) || /\bphpdebugbar\b/.test(cls)) return true;
            return false;
        }
        function baseSel(el, tag) {
            if (el.id) return '#' + CSS.escape(el.id);
            if (el.name) return tag + '[name="' + el.name.replace(/"/g, '\\\\\\\\"') + '"]';
            if (el.placeholder) return tag + '[placeholder="' + el.placeholder.replace(/"/g, '\\\\\\\\"') + '"]';
            if (el.dataset && el.dataset.field) return tag + '[data-field="' + el.dataset.field.replace(/"/g, '\\\\\\\\"') + '"]';
            return null;
        }
        function nthSel(el, tag) {
            // Build :nth-of-type selector for duplicate-name fields
            const parent = el.parentElement;
            if (!parent) return null;
            const siblings = parent.querySelectorAll(tag);
            let idx = 1;
            for (const sib of siblings) {
                if (sib === el) break;
                idx++;
            }
            const pid = parent.id ? '#' + CSS.escape(parent.id) + ' > ' : '';
            return pid + tag + ':nth-of-type(' + idx + ')';
        }
        // inputs
        for (const inp of document.querySelectorAll('input')) {
            if (!isVisible(inp)) continue;
            if (isRichTextEditorInternal(inp)) continue;
            const t = (inp.type || 'text').toLowerCase();
            if (['hidden','csrf','submit','button'].includes(t)) continue;
            const bs = baseSel(inp, 'input');
            let sel = bs ? uniqueSel(bs) : null;
            if (!sel) sel = nthSel(inp, 'input');
            if (!sel || seen.has(sel)) continue;
            seen.add(sel);
            fields.push({
                selector: sel, field_type: t,
                name: inp.name || inp.dataset.field || '', id_attr: inp.id || '',
                placeholder: inp.placeholder || '',
                label: inp.getAttribute('aria-label') || '',
                tag: 'input',
            });
        }
        // textareas (including code-editor detection for both visible and hidden)
        for (const ta of document.querySelectorAll('textarea')) {
            if (isRichTextEditorInternal(ta)) continue;
            const vis = isVisible(ta);
            // Detect ACE / CodeMirror overlay regardless of visibility
            const aceEl = ta.closest('.ace_editor')
                || (ta.nextElementSibling && ta.nextElementSibling.classList
                    && ta.nextElementSibling.classList.contains('ace_editor')
                    ? ta.nextElementSibling : null)
                || (ta.parentElement && ta.parentElement.querySelector('.ace_editor'));
            const cmEl = ta.nextElementSibling && ta.nextElementSibling.classList
                && ta.nextElementSibling.classList.contains('CodeMirror')
                ? ta.nextElementSibling : null;
            const isCodeEditor = !!(aceEl || cmEl);
            // Skip non-visible, non-code-editor textareas
            if (!vis && !isCodeEditor) continue;
            // For ACE editors: prefer the ACE div's ID as selector anchor
            let sel = null;
            const editorDiv = aceEl || cmEl;
            if (isCodeEditor && editorDiv && editorDiv.id) {
                sel = '#' + CSS.escape(editorDiv.id);
            }
            if (!sel) {
                const bs = baseSel(ta, 'textarea');
                sel = bs ? uniqueSel(bs) : null;
            }
            if (!sel) sel = nthSel(ta, 'textarea');
            if (!sel || seen.has(sel)) continue;
            seen.add(sel);
            const entry = {
                selector: sel, field_type: 'textarea',
                name: ta.name || '', id_attr: ta.id || '',
                placeholder: ta.placeholder || '',
                label: ta.getAttribute('aria-label') || '',
                tag: 'textarea',
            };
            if (isCodeEditor) {
                entry.code_editor = aceEl ? 'ace' : 'codemirror';
                // Use the editor div's ID as a classification hint
                if (editorDiv && editorDiv.id) entry.id_attr = editorDiv.id;
            }
            fields.push(entry);
        }
        // selects
        for (const s of document.querySelectorAll('select')) {
            if (!isVisible(s)) continue;
            if (isRichTextEditorInternal(s)) continue;
            const bs = baseSel(s, 'select');
            let sel = bs ? uniqueSel(bs) : null;
            if (!sel) sel = nthSel(s, 'select');
            if (!sel || seen.has(sel)) continue;
            seen.add(sel);
            const opts = [];
            for (const o of s.options) {
                const v = o.value, t = (o.textContent||'').trim();
                if (v || t) opts.push(v || t);
            }
            fields.push({
                selector: sel, field_type: 'select',
                name: s.name || '', id_attr: s.id || '',
                placeholder: '', label: s.getAttribute('aria-label') || '',
                tag: 'select', options: opts,
            });
        }
        return fields;
    }"""

    @staticmethod
    def enrich_form_fields_from_dom(perception: "Perception", page: Any) -> int:
        """Discover visible form fields from live DOM that regex missed.

        Handles:
        - Fields without id/name (uses placeholder or nth-of-type selectors)
        - Duplicate-name fields (falls back to :nth-of-type disambiguation)
        - Dynamically injected fields (popup/modal/AJAX content)

        Returns count of fields added.
        """
        try:
            live_fields = page.evaluate(PagePerceptor._LIVE_FORM_FIELDS_JS) or []
        except Exception:
            return 0

        existing_selectors = {ff.selector for ff in perception.form_fields}
        added = 0

        for lf in live_fields:
            sel = lf.get("selector", "")
            if not sel or sel in existing_selectors:
                continue
            ft = lf.get("field_type", "text")
            name = lf.get("name", "")
            id_attr = lf.get("id_attr", "")
            placeholder = lf.get("placeholder", "")
            label = lf.get("label", "")
            role = PagePerceptor._classify_field(ft, name, id_attr, placeholder, label)
            opts = lf.get("options", [])
            ce = lf.get("code_editor", "")
            perception.form_fields.append(FormField(
                selector=sel,
                field_type=ft,
                name=name,
                placeholder=placeholder,
                label=label,
                semantic_role=role,
                options=opts,
                code_editor=ce,
            ))
            existing_selectors.add(sel)
            added += 1

        return added

    # ---- Live DOM enrichment for dynamic content ----

    _LIVE_SELECT_OPTIONS_JS = """() => {
        const results = [];
        for (const sel of document.querySelectorAll('select')) {
            const style = window.getComputedStyle(sel);
            if (style.display === 'none' || style.visibility === 'hidden'
                || sel.offsetHeight === 0) continue;
            const id = sel.id;
            const name = sel.name || '';
            const selector = id ? '#' + CSS.escape(id)
                : (name ? 'select[name="' + name.replace(/"/g, '\\\\"') + '"]' : null);
            if (!selector) continue;
            const opts = [];
            for (const opt of sel.options) {
                const v = opt.value;
                const t = (opt.textContent || '').trim();
                if (!v && !t) continue;
                opts.push(v || t);
            }
            results.push({selector, options: opts});
        }
        return results;
    }"""

    @staticmethod
    def enrich_select_options(perception: Perception, page: Any) -> int:
        """Enrich FormField.options with live DOM <option> values.

        Handles dynamically generated <select> options that aren't in the
        raw HTML (e.g. JS-populated dropdowns, AJAX-loaded lists).
        Also discovers new <select> elements not found by regex extraction.

        Returns count of fields enriched.
        """
        try:
            live_selects = page.evaluate(PagePerceptor._LIVE_SELECT_OPTIONS_JS) or []
        except Exception:
            return 0

        enriched = 0
        existing_selectors = {ff.selector for ff in perception.form_fields}

        for live in live_selects:
            sel = live["selector"]
            opts = live.get("options", [])
            if not opts:
                continue

            # Try to find matching FormField and enrich its options
            matched = False
            for ff in perception.form_fields:
                if ff.selector == sel:
                    if not ff.options or len(opts) > len(ff.options):
                        ff.options = opts
                        enriched += 1
                    matched = True
                    break

            # If not found in regex-extracted fields, add as new field
            if not matched and sel not in existing_selectors:
                perception.form_fields.append(FormField(
                    selector=sel,
                    field_type="select",
                    name=sel,
                    semantic_role="SELECT",
                    options=opts,
                ))
                existing_selectors.add(sel)
                enriched += 1

        return enriched
