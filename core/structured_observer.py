"""Structured Observer Snapshot.

This module is intentionally observation-only.  It extracts actionable DOM
elements with text, semantic attributes, and bounding boxes so later Decider /
Widget Matcher layers can reason over stable element ids instead of pixels.
"""

from __future__ import annotations

import hashlib
from typing import Any, Dict, List


_ACTIONABLE_JS = r"""(maxElements) => {
    const actionableSelector = [
        'a[href]',
        'button',
        'input:not([type="hidden"])',
        'textarea',
        'select',
        '[role="button"]',
        '[role="link"]',
        '[role="menuitem"]',
        '[role="tab"]',
        '[role="option"]',
        '[role="checkbox"]',
        '[role="radio"]',
        '[onclick]',
        '[tabindex]'
    ].join(',');

    function textOf(el) {
        const value = el.value || '';
        const inner = el.innerText || el.textContent || '';
        return String(value || inner || '').replace(/\s+/g, ' ').trim().slice(0, 180);
    }

    function isVisible(el) {
        const style = window.getComputedStyle(el);
        const rect = el.getBoundingClientRect();
        if (style.display === 'none' || style.visibility === 'hidden' || Number(style.opacity || 1) === 0) {
            return false;
        }
        if (rect.width <= 0 || rect.height <= 0) {
            return false;
        }
        return rect.bottom >= 0 && rect.right >= 0 && rect.top <= window.innerHeight && rect.left <= window.innerWidth;
    }

    function cssEscape(value) {
        if (window.CSS && window.CSS.escape) {
            return window.CSS.escape(value);
        }
        return String(value).replace(/["\\#.;:[\],>+~*^$|=]/g, '\\$&');
    }

    function selectorFor(el) {
        if (el.id) {
            return '#' + cssEscape(el.id);
        }
        const name = el.getAttribute('name');
        if (name) {
            return el.tagName.toLowerCase() + '[name="' + String(name).replace(/"/g, '\\"') + '"]';
        }
        const aria = el.getAttribute('aria-label');
        if (aria && aria.length <= 80) {
            return el.tagName.toLowerCase() + '[aria-label="' + String(aria).replace(/"/g, '\\"') + '"]';
        }
        const parts = [];
        let node = el;
        while (node && node.nodeType === Node.ELEMENT_NODE && node !== document.body && parts.length < 5) {
            let part = node.tagName.toLowerCase();
            const parent = node.parentElement;
            if (parent) {
                const siblings = Array.from(parent.children).filter(s => s.tagName === node.tagName);
                if (siblings.length > 1) {
                    part += ':nth-of-type(' + (siblings.indexOf(node) + 1) + ')';
                }
            }
            parts.unshift(part);
            node = parent;
        }
        return parts.join(' > ');
    }

    const seen = new Set();
    const elements = [];
    for (const el of Array.from(document.querySelectorAll(actionableSelector))) {
        if (elements.length >= maxElements) {
            break;
        }
        if (!isVisible(el)) {
            continue;
        }
        const selector = selectorFor(el);
        if (!selector || seen.has(selector)) {
            continue;
        }
        seen.add(selector);
        const rect = el.getBoundingClientRect();
        elements.push({
            selector,
            tag: el.tagName.toLowerCase(),
            role: el.getAttribute('role') || '',
            type: el.getAttribute('type') || '',
            id: el.id || '',
            name: el.getAttribute('name') || '',
            text: textOf(el),
            aria_label: el.getAttribute('aria-label') || '',
            title: el.getAttribute('title') || '',
            placeholder: el.getAttribute('placeholder') || '',
            href: el.href || el.getAttribute('href') || '',
            disabled: Boolean(el.disabled || el.getAttribute('aria-disabled') === 'true'),
            // A control that reveals navigation instead of performing it. Whole
            // sections of an app hang off these: gadael renders its Admin menu
            // items only once the root is clicked, so 50 of its 90 routes were
            // unreachable and never appeared as links anywhere. Decided here
            // because the class attribute is not otherwise exported, and the
            // downstream rule that looks for "dropdown-toggle" was matching
            // against the selector and the text, neither of which contains it.
            menu_root: (function () {
                const cls = String(el.className && el.className.baseVal !== undefined
                    ? el.className.baseVal : (el.className || ''));
                if (/dropdown-toggle|menu-toggle|has-dropdown|navbar-toggle|caret-toggle/i.test(cls)) {
                    return true;
                }
                if (el.hasAttribute('aria-haspopup') || el.hasAttribute('data-toggle')
                    || el.hasAttribute('bs-dropdown')) {
                    return true;
                }
                // An anchor that goes nowhere but carries a disclosure caret is
                // a menu root in every CSS framework that ships one.
                const href = el.getAttribute('href');
                const inert = href === null || href === '' || href === '#';
                return Boolean(inert && el.tagName === 'A'
                    && el.querySelector('.caret, .fa-caret-down, .chevron, svg'));
            })(),
            bbox: {
                x: Math.round(rect.x),
                y: Math.round(rect.y),
                width: Math.round(rect.width),
                height: Math.round(rect.height)
            }
        });
    }

    return {
        title: document.title || '',
        ready_state: document.readyState || '',
        viewport: {
            width: window.innerWidth,
            height: window.innerHeight,
            scroll_x: Math.round(window.scrollX || 0),
            scroll_y: Math.round(window.scrollY || 0)
        },
        elements
    };
}"""


def _stable_id(url: str, element: Dict[str, Any]) -> str:
    seed = "|".join(
        str(element.get(key, "") or "")
        for key in ("selector", "tag", "role", "type", "name", "aria_label", "text")
    )
    digest = hashlib.sha1(f"{url}|{seed}".encode("utf-8", "ignore")).hexdigest()
    return f"el_{digest[:12]}"


def capture_structured_observer_snapshot(
    page: Any,
    *,
    state: Dict[str, Any] | None = None,
    perception: Any = None,
    step: int = 0,
    max_elements: int = 80,
) -> Dict[str, Any]:
    """Capture a structured, action-oriented page snapshot from Playwright."""
    state = state or {}
    url = str(state.get("url") or getattr(page, "url", "") or "")
    raw = page.evaluate(_ACTIONABLE_JS, int(max_elements))
    if not isinstance(raw, dict):
        raw = {}
    elements: List[Dict[str, Any]] = []
    for idx, element in enumerate(raw.get("elements") or []):
        if not isinstance(element, dict):
            continue
        item = dict(element)
        item["observer_id"] = _stable_id(url, item)
        item["index"] = idx
        elements.append(item)

    page_type = ""
    if perception is not None:
        raw_type = getattr(perception, "page_type", "")
        page_type = getattr(raw_type, "value", str(raw_type or ""))

    return {
        "schema_version": 1,
        "step": step,
        "url": url,
        "title": str(raw.get("title") or state.get("title") or ""),
        "ready_state": str(raw.get("ready_state") or ""),
        "page_type": page_type,
        "viewport": raw.get("viewport") or {},
        "element_count": len(elements),
        "elements": elements,
    }
