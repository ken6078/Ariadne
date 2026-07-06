from __future__ import annotations

from typing import Dict, List, Set
import re

from agent_framework.ports import IViewportFilter

try:
    from bs4 import BeautifulSoup, NavigableString
except ImportError:
    BeautifulSoup = None
    NavigableString = None


class SemanticResourceViewport(IViewportFilter):
    """
    Adapter layer component for semantic DOM filtering based on resource tags.

    Transforms raw HTML into a compact, semantically-focused DOM by:
    1. Expanding resource tags into associated keywords via heuristics engine
    2. Keeping interactive elements (input, button, label, a) with relevant text
    3. Pruning non-interactive containers that don't match resource context
    4. Maintaining parent node paths for structural integrity
    5. Fallback expansion if filtered result is too small
    """

    DEFAULT_FALLBACK_THRESHOLD = 5
    MIN_INTERACTIVE_ELEMENTS = 3

    SEMANTIC_WEIGHTS = {
        "ACCOUNT": ["email", "username", "user", "login", "account", "signin", "sign-in", "sign in", "password"],
        "PASSWORD": ["password", "pass", "pwd", "secret", "credential"],
        "EMAIL": ["email", "e-mail", "mail", "address"],
        "SEARCH_QUERY": ["search", "query", "find", "keyword", "input"],
        "PAYMENT": ["card", "credit", "debit", "pay", "payment", "checkout", "billing"],
        "OTP": ["otp", "code", "verify", "one-time", "token"],
        "USERNAME": ["username", "user", "login", "name", "account"],
    }

    NOISE_KEYWORDS = [
        "footer",
        "copyright",
        "advertisement",
        "advert",
        "banner",
        "promo",
        "sidebar",
        "breadcrumb",
        "newsletter",
        "subscribe",
        "cookie",
        "modal-background",
        "sf-dump",
        "sf-toolbar",
        "phpdebugbar",
    ]

    INTERACTIVE_TAGS = {"input", "button", "select", "textarea", "a", "label"}
    _NOISE_TEXT_RE = re.compile(
        r"(phpdebugbar|sf-dump|sf-toolbar|root\.insertBefore\(search|SearchState\(\)|debugbar|function\s*\(|var\s+state\s*=)",
        re.IGNORECASE,
    )
    _NOISE_HREF_PREFIXES = ("javascript:", "phpstorm:", "mailto:", "tel:", "data:")

    def __init__(self, fallback_threshold: int = DEFAULT_FALLBACK_THRESHOLD) -> None:
        self.fallback_threshold = fallback_threshold
        if BeautifulSoup is None:
            raise ImportError("BeautifulSoup4 is required for SemanticResourceViewport")

    def clean_dom(self, raw_html: str, target_resources: List[str]) -> str:
        """Filter raw HTML into a compact, semantically-focused version."""
        if not raw_html or not raw_html.strip():
            return ""

        try:
            soup = BeautifulSoup(raw_html, "html.parser")
        except Exception:
            return ""

        keywords = self._expand_resource_tags(target_resources)
        filtered_soup = self._filter_by_keywords(soup, keywords)
        interactive_count = self._count_interactive_elements(filtered_soup)

        if interactive_count < self.MIN_INTERACTIVE_ELEMENTS:
            filtered_soup = self._fallback_expand(soup, keywords)

        cleaned = self._sanitize_html(filtered_soup)
        return str(cleaned)

    def get_actionable_elements(self, raw_html: str, required_resources: List[str]) -> List[Dict[str, str]]:
        if not raw_html or not raw_html.strip():
            return []

        try:
            soup = BeautifulSoup(raw_html, "html.parser")
        except Exception:
            return []

        keywords = self._expand_resource_tags(required_resources)
        candidates: List[Dict[str, str]] = []

        for element in soup.find_all(self.INTERACTIVE_TAGS):
            if self._is_noise_element(element):
                continue

            selector = self._selector_for(element)
            if not selector:
                continue

            text = (element.get_text() or "").strip()
            if self._is_noise_text(text):
                continue
            attrs = {
                "placeholder": str(element.get("placeholder") or ""),
                "name": str(element.get("name") or ""),
                "aria_label": str(element.get("aria-label") or ""),
                "id": str(element.get("id") or ""),
                "type": str(element.get("type") or ""),
                "value": str(element.get("value") or ""),
                "text": text,
                "tag": str(element.name or ""),
                "selector": selector,
            }

            content = " ".join(
                [
                    attrs["placeholder"],
                    attrs["name"],
                    attrs["aria_label"],
                    attrs["id"],
                    attrs["value"],
                    attrs["text"],
                ]
            ).lower()
            score = sum(1 for keyword in keywords if keyword.lower() in content)
            attrs["score"] = str(score)
            candidates.append(attrs)

        # Second pass: custom interactive elements (ARIA roles, data attributes)
        seen_selectors = {c["selector"] for c in candidates if c.get("selector")}
        _INTERACTIVE_ROLES = {
            "button", "tab", "menuitem", "menu", "link", "option",
            "switch", "checkbox", "radio", "combobox", "listbox",
        }
        for element in soup.find_all(True):
            if element.name in self.INTERACTIVE_TAGS:
                continue  # already handled in first pass
            if element.name in {"script", "style", "meta", "link", "html", "body"}:
                continue

            # Check for custom interactivity signals
            is_interactive = False
            role = str(element.get("role") or "").strip().lower()
            if role in _INTERACTIVE_ROLES:
                is_interactive = True
            if element.get("data-toggle"):
                is_interactive = True
            if element.get("onclick"):
                is_interactive = True
            if element.get("aria-expanded") is not None:
                is_interactive = True
            tabindex = element.get("tabindex")
            if tabindex is not None:
                try:
                    if int(tabindex) >= 0:
                        is_interactive = True
                except (ValueError, TypeError):
                    pass
            class_attr = element.get("class", [])
            if isinstance(class_attr, list):
                cls = " ".join(str(c) for c in class_attr)
            else:
                cls = str(class_attr or "")
            if "dropdown-toggle" in cls:
                is_interactive = True
            # component= attribute (NodeBB / custom frameworks) on compact elements
            component = str(element.get("component") or "").strip()
            if component and element.name in {"span", "li", "nav"}:
                is_interactive = True

            if not is_interactive:
                continue

            selector = self._selector_for(element)
            if not selector or selector in seen_selectors:
                continue
            seen_selectors.add(selector)

            text = (element.get_text() or "").strip()
            if self._is_noise_text(text):
                continue
            attrs = {
                "placeholder": "",
                "name": str(element.get("name") or ""),
                "aria_label": str(element.get("aria-label") or ""),
                "id": str(element.get("id") or ""),
                "type": str(element.get("type") or ""),
                "value": str(element.get("value") or ""),
                "text": text,
                "tag": str(element.name or ""),
                "selector": selector,
            }
            content = " ".join([
                attrs["name"], attrs["aria_label"], attrs["id"],
                attrs["value"], attrs["text"],
            ]).lower()
            score = sum(1 for keyword in keywords if keyword.lower() in content)
            attrs["score"] = str(score)
            candidates.append(attrs)

        candidates.sort(key=lambda item: int(item.get("score", "0")), reverse=True)
        return candidates

    def _expand_resource_tags(self, target_resources: List[str]) -> Set[str]:
        """Expand resource tags into associated keywords."""
        keywords = set()
        for resource in target_resources:
            resource_upper = str(resource).upper().strip()
            if resource_upper in self.SEMANTIC_WEIGHTS:
                keywords.update(self.SEMANTIC_WEIGHTS[resource_upper])
            else:
                keywords.add(resource_upper.lower())
        return keywords

    def _filter_by_keywords(self, soup, keywords: Set[str]):
        """Recursively filter DOM, keeping elements with matching keywords."""
        to_remove = []
        
        for element in soup.find_all(True):
            if element.name in {"script", "style", "meta", "link"}:
                to_remove.append(element)
                continue

            if isinstance(element, NavigableString):
                continue

            if element.name in {"html", "body"}:
                continue

            if self._is_noise_element(element):
                to_remove.append(element)
                continue

            if element.name in self.INTERACTIVE_TAGS:
                if not self._has_relevant_text(element, keywords):
                    to_remove.append(element)
                continue

            if element.name in {"div", "section", "article", "span", "p"}:
                if not self._has_relevant_descendant(element, keywords):
                    to_remove.append(element)

        for element in to_remove:
            element.decompose()

        return soup

    def _is_noise_element(self, element) -> bool:
        """Check if element is noise (footer, ad, etc.)."""
        if element.attrs is None:
            element.attrs = {}
            
        tag = element.name or ""
        
        class_attr = element.attrs.get("class", [])
        if isinstance(class_attr, list):
            class_str = " ".join(str(c) for c in class_attr)
        else:
            class_str = str(class_attr or "")
            
        id_attr = str(element.attrs.get("id", "") or "")
        attrs_str = f"{class_str} {id_attr}".lower()
        text = (element.get_text() or "").lower()
        href = str(element.attrs.get("href", "") or "").strip().lower()

        if tag in {"footer", "aside"}:
            return True
        if tag == "nav" and not element.get("component") and not element.get("role"):
            return True

        for noise_kw in self.NOISE_KEYWORDS:
            if noise_kw in attrs_str or noise_kw in text:
                return True

        if element.attrs.get("hidden") or element.attrs.get("aria-hidden") == "true":
            return True
        if href.startswith(self._NOISE_HREF_PREFIXES):
            return True
        if self._is_noise_text(text):
            return True

        return False

    def _is_noise_text(self, text: str) -> bool:
        raw = str(text or "").strip()
        if not raw:
            return False
        if len(raw) > 240:
            return True
        return bool(self._NOISE_TEXT_RE.search(raw))

    def _has_relevant_text(self, element, keywords: Set[str]) -> bool:
        """Check if interactive element has relevant text."""
        text = (element.get_text() or "").lower()
        placeholder = (element.get("placeholder") or "").lower()
        label_for = element.get("aria-label", "").lower()
        content = " ".join([text, placeholder, label_for])

        return any(kw.lower() in content for kw in keywords)

    def _has_relevant_descendant(self, element, keywords: Set[str]) -> bool:
        """Check if container has interactive descendants with relevant keywords."""
        for interactive in element.find_all(self.INTERACTIVE_TAGS):
            if self._has_relevant_text(interactive, keywords):
                return True
        return False

    def _count_interactive_elements(self, soup) -> int:
        """Count interactive elements in filtered soup."""
        count = 0
        for tag in self.INTERACTIVE_TAGS:
            count += len(soup.find_all(tag))
        return count

    def _fallback_expand(self, soup, keywords: Set[str]):
        """Fallback: expand search to neighboring elements if too few results."""
        to_remove = []
        
        for element in soup.find_all(True):
            if element.name in {"script", "style", "meta", "link"}:
                to_remove.append(element)
                continue

            if isinstance(element, NavigableString):
                continue

            if element.name in {"html", "body"}:
                continue

            if self._is_noise_element(element):
                to_remove.append(element)
                continue

            if element.name in {"div", "section", "article"}:
                if element.find_all(self.INTERACTIVE_TAGS):
                    continue
                if self._has_moderate_relevance(element, keywords):
                    continue
                to_remove.append(element)

        for element in to_remove:
            element.decompose()

        return soup

    def _has_moderate_relevance(self, element, keywords: Set[str]) -> bool:
        """Check if element has moderate relevance (contains form, labels, etc.)."""
        tag = element.name or ""
        text = (element.get_text() or "").lower()

        form_keywords = ["form", "login", "signin", "register", "signup", "create account"]
        for form_kw in form_keywords:
            if form_kw in text:
                return True

        label_count = len(element.find_all("label"))
        input_count = len(element.find_all("input"))
        if label_count > 0 or input_count > 0:
            return True

        return False

    def _sanitize_html(self, soup):
        """Remove inline styles, scripts, and unnecessary attributes."""
        for element in soup.find_all(True):
            if element.name in {"script", "style"}:
                element.decompose()
                continue

            if element.attrs is not None:
                element.attrs = self._sanitize_attributes(element.attrs)

        return soup

    def _sanitize_attributes(self, attrs: Dict) -> Dict:
        """Keep only essential attributes."""
        essential = {"id", "name", "type", "placeholder", "value", "aria-label", "role", "href", "for", "data-toggle", "component", "data-action"}
        sanitized = {}

        for key, value in attrs.items():
            if key in essential:
                if key == "class":
                    if isinstance(value, list):
                        value = " ".join(str(v) for v in value)
                    else:
                        value = str(value or "")
                    if self._is_semantic_class(value):
                        sanitized[key] = value
                else:
                    if value is not None:
                        sanitized[key] = str(value)

        return sanitized

    def _is_semantic_class(self, class_str: str) -> bool:
        """Check if class name has semantic value."""
        noise_classes = {"hidden", "d-none", "display-none", "invisible"}
        return not any(nc in class_str.lower() for nc in noise_classes)

    def _selector_for(self, element) -> str:
        element_id = str(element.get("id") or "").strip()
        if element_id:
            # Escape colons for CSS (NodeBB uses ids like "persona:menus:legacy-layout")
            escaped_id = element_id.replace(":", "\\:")
            return f"#{escaped_id}"

        name = str(element.get("name") or "").strip()
        if name:
            return f"{element.name}[name=\"{name}\"]"

        aria_label = str(element.get("aria-label") or "").strip()
        if aria_label:
            escaped = aria_label.replace('"', '\\"')
            return f"{element.name}[aria-label=\"{escaped}\"]"

        # Fallback: type attribute (e.g. button[type="submit"])
        type_attr = str(element.get("type") or "").strip()
        if type_attr:
            # For buttons with only type="button", use text content to
            # disambiguate (e.g. KeystoneJS filter dropdown options).
            text = (element.get_text() or "").strip()
            if type_attr == "button" and text:
                escaped_text = text.replace('"', '\\"')
                return f'{element.name}:has-text("{escaped_text}")'
            return f"{element.name}[type=\"{type_attr}\"]"

        # Fallback: href attribute (e.g. a[href="/owners/new"])
        href = str(element.get("href") or "").strip()
        if href and href not in ("#", "javascript:void(0)", "javascript:;"):
            escaped = href.replace('"', '\\"')
            return f"{element.name}[href=\"{escaped}\"]"

        # Fallback: data-toggle attribute (Bootstrap dropdowns)
        data_toggle = str(element.get("data-toggle") or "").strip()
        if data_toggle:
            escaped = data_toggle.replace('"', '\\"')
            return f"{element.name}[data-toggle=\"{escaped}\"]"

        # Fallback: role attribute (ARIA interactive roles)
        role = str(element.get("role") or "").strip()
        if role:
            escaped = role.replace('"', '\\"')
            return f"{element.name}[role=\"{escaped}\"]"

        # Fallback: component attribute (NodeBB / custom frameworks)
        component = str(element.get("component") or "").strip()
        if component:
            escaped = component.replace('"', '\\"')
            return f"[component=\"{escaped}\"]"

        # Fallback: value attribute
        value = str(element.get("value") or "").strip()
        if value:
            escaped = value.replace('"', '\\"')
            return f"{element.name}[value=\"{escaped}\"]"

        # Fallback: CSS class-based selector
        class_attr = element.get("class", [])
        if isinstance(class_attr, list):
            classes = [str(c).strip() for c in class_attr if str(c).strip()]
        else:
            classes = str(class_attr or "").split()
        semantic = [c for c in classes if len(c) > 2 and not c.startswith("col-")]
        if semantic:
            return f"{element.name}.{semantic[0]}"

        return ""
