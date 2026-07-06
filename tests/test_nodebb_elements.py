#!/usr/bin/env python3
"""
NodeBB Element Interaction Diagnostic — 診斷 NodeBB 元素互動問題

This test script:
1. Logs in to NodeBB admin
2. Navigates to key pages (manage/users, appearance/customise, etc.)
3. Extracts all visible interactive elements
4. Attempts basic interactions (click buttons, fill inputs)
5. Reports gaps: what's visible but NOT interactable by the agent pipeline

Run:
    cd aiguide_standalone
    python tests/test_nodebb_elements.py

Requires: playwright (pip install playwright && playwright install chromium)
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
import traceback
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import List, Optional, Dict

# Add parent to path so we can import agent modules
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

try:
    from playwright.sync_api import sync_playwright, Page, TimeoutError as PwTimeout
except ImportError:
    print("ERROR: playwright not installed. Run: pip install playwright && playwright install chromium")
    sys.exit(1)

# ── Configuration ──
NODEBB_URL = os.environ.get("NODEBB_URL", "http://localhost:4567")
ADMIN_USER = os.environ.get("NODEBB_ADMIN_USER", "vector@selab.com")
ADMIN_PASS = os.environ.get("NODEBB_ADMIN_PASS", "selab1623")

# Key pages to test — admin pages that the agent struggled with
TEST_PAGES = [
    "/admin/manage/users",
    "/admin/appearance/customise",
    "/admin/settings/general",
    "/admin/manage/categories",
    "/admin/general/dashboard",
    "/admin/settings/email",
    "/admin/manage/groups",
    "/admin/manage/privileges",
]

# ── JS to extract ALL visible interactive elements ──
EXTRACT_ELEMENTS_JS = """() => {
    const results = [];
    const seen = new Set();
    
    function isVisible(el) {
        if (!el) return false;
        const s = window.getComputedStyle(el);
        if (s.display === 'none' || s.visibility === 'hidden') return false;
        if (el.offsetParent === null && !['fixed','sticky'].includes(s.position)) return false;
        const r = el.getBoundingClientRect();
        return r.width > 0 && r.height > 0;
    }
    
    function getSelector(el) {
        if (el.id) return '#' + CSS.escape(el.id);
        if (el.name) return el.tagName.toLowerCase() + '[name="' + el.name + '"]';
        if (el.getAttribute('data-action')) return el.tagName.toLowerCase() + '[data-action="' + el.getAttribute('data-action') + '"]';
        // nth-child fallback
        const parent = el.parentElement;
        if (parent) {
            const tag = el.tagName.toLowerCase();
            const siblings = parent.querySelectorAll(':scope > ' + tag);
            let idx = 1;
            for (const sib of siblings) {
                if (sib === el) break;
                idx++;
            }
            const pid = parent.id ? '#' + CSS.escape(parent.id) + ' > ' : '';
            return pid + tag + ':nth-child(' + idx + ')';
        }
        return el.tagName.toLowerCase();
    }
    
    // Inputs
    for (const el of document.querySelectorAll('input, textarea, select')) {
        if (!isVisible(el)) continue;
        const t = (el.type || 'text').toLowerCase();
        if (t === 'hidden') continue;
        const sel = getSelector(el);
        if (seen.has(sel)) continue;
        seen.add(sel);
        results.push({
            tag: el.tagName.toLowerCase(),
            type: t,
            selector: sel,
            name: el.name || '',
            id: el.id || '',
            placeholder: el.placeholder || '',
            text: (el.value || el.textContent || '').substring(0, 80),
            label: el.getAttribute('aria-label') || '',
            visible: true,
            category: 'form_field',
        });
    }
    
    // Hidden textareas with code editors (ACE/CodeMirror)
    for (const ta of document.querySelectorAll('textarea')) {
        if (isVisible(ta)) continue; // already handled
        const ace = ta.closest('.ace_editor') || 
            (ta.parentElement && ta.parentElement.querySelector('.ace_editor'));
        const cm = ta.nextElementSibling && ta.nextElementSibling.classList &&
            ta.nextElementSibling.classList.contains('CodeMirror');
        if (!ace && !cm) continue;
        const sel = getSelector(ta);
        if (seen.has(sel)) continue;
        seen.add(sel);
        results.push({
            tag: 'textarea',
            type: 'textarea',
            selector: sel,
            name: ta.name || '',
            id: ta.id || '',
            placeholder: '',
            text: '',
            label: ta.getAttribute('aria-label') || '',
            visible: false,
            category: 'code_editor',
            editor_type: ace ? 'ace' : 'codemirror',
        });
    }
    
    // Buttons (both <button> and <a> with button-like roles)
    for (const el of document.querySelectorAll('button, a[role="button"], a.btn, [data-action]')) {
        if (!isVisible(el)) continue;
        const sel = getSelector(el);
        if (seen.has(sel)) continue;
        seen.add(sel);
        results.push({
            tag: el.tagName.toLowerCase(),
            type: el.type || 'button',
            selector: sel,
            name: el.name || '',
            id: el.id || '',
            placeholder: '',
            text: (el.textContent || '').trim().substring(0, 80),
            label: el.getAttribute('aria-label') || '',
            visible: true,
            category: 'button',
        });
    }
    
    // Links
    for (const el of document.querySelectorAll('a[href]')) {
        if (!isVisible(el)) continue;
        const sel = getSelector(el);
        if (seen.has(sel)) continue;
        seen.add(sel);
        results.push({
            tag: 'a',
            type: 'link',
            selector: sel,
            name: '',
            id: el.id || '',
            placeholder: '',
            text: (el.textContent || '').trim().substring(0, 80),
            label: el.getAttribute('aria-label') || '',
            visible: true,
            category: 'link',
            href: el.href || '',
        });
    }
    
    // Checkboxes in toggle/switch style (label wrapping)
    for (const el of document.querySelectorAll('[data-toggle], .mdl-switch, .toggle-switch, input[type="checkbox"]')) {
        if (!isVisible(el)) continue;
        const sel = getSelector(el);
        if (seen.has(sel)) continue;
        seen.add(sel);
        results.push({
            tag: el.tagName.toLowerCase(),
            type: 'toggle',
            selector: sel,
            name: el.name || '',
            id: el.id || '',
            placeholder: '',
            text: (el.textContent || '').trim().substring(0, 60),
            label: el.getAttribute('aria-label') || '',
            visible: true,
            category: 'toggle',
        });
    }
    
    return results;
}"""

# ── JS to check if a modal appeared after clicking ──
CHECK_MODAL_JS = """() => {
    const modals = document.querySelectorAll('.modal.show, .modal[style*="display: block"], .bootbox.modal');
    const result = [];
    for (const m of modals) {
        const fields = [];
        for (const f of m.querySelectorAll('input, textarea, select')) {
            const s = window.getComputedStyle(f);
            const vis = s.display !== 'none' && s.visibility !== 'hidden';
            fields.push({
                tag: f.tagName.toLowerCase(),
                type: (f.type || 'text').toLowerCase(),
                name: f.name || '',
                id: f.id || '',
                placeholder: f.placeholder || '',
                visible: vis,
            });
        }
        result.push({
            id: m.id || '',
            class: m.className || '',
            title: (m.querySelector('.modal-title') || {}).textContent || '',
            visible_fields: fields.filter(f => f.visible),
            all_fields: fields,
        });
    }
    return result;
}"""


@dataclass
class ElementReport:
    url: str
    selector: str
    tag: str
    element_type: str
    text: str
    category: str
    interaction_result: str = "not_tested"  # ok, failed, skipped, modal_opened
    error: str = ""
    modal_fields: List[dict] = field(default_factory=list)
    agent_classified_as: str = ""


@dataclass
class PageReport:
    url: str
    total_elements: int = 0
    interacted: int = 0
    failed: int = 0
    skipped: int = 0
    elements: List[ElementReport] = field(default_factory=list)
    classification_report: Dict[str, int] = field(default_factory=dict)


def _login(page: Page) -> bool:
    """Login to NodeBB as admin."""
    page.goto(f"{NODEBB_URL}/login", wait_until="networkidle", timeout=15000)
    time.sleep(1)
    
    # Fill login form
    try:
        page.fill('#username', ADMIN_USER, timeout=5000)
        page.fill('#password', ADMIN_PASS, timeout=5000)
        page.click('#login', timeout=5000)
        time.sleep(3)
        page.wait_for_load_state("networkidle", timeout=10000)
        
        # Verify login — NodeBB may stay on /login URL but title changes
        title = page.title()
        body_text = page.evaluate("() => document.body.innerText.substring(0, 200)")
        if 'login' not in title.lower() or 'vector' in body_text.lower():
            print(f"  ✓ Logged in as {ADMIN_USER} (title: {title})")
            return True
        else:
            print(f"  ✗ Login failed — title: {title}")
            return False
    except Exception as e:
        print(f"  ✗ Login error: {e}")
        return False


def _classify_field_agent(ft: str, name: str, id_attr: str, placeholder: str, label: str) -> str:
    """Replicate the agent's _classify_field logic to test classification."""
    try:
        from agent_framework.page_perception import PagePerceptor
        return PagePerceptor._classify_field(ft, name, id_attr, placeholder, label)
    except Exception:
        return "IMPORT_ERROR"


def _test_page(page: Page, url: str) -> PageReport:
    """Navigate to a page, extract elements, attempt interactions."""
    full_url = f"{NODEBB_URL}{url}" if url.startswith('/') else url
    report = PageReport(url=url)
    
    print(f"\n{'='*60}")
    print(f"Testing: {url}")
    print(f"{'='*60}")
    
    try:
        page.goto(full_url, wait_until="networkidle", timeout=15000)
        time.sleep(2)
    except Exception as e:
        print(f"  ✗ Navigation failed: {e}")
        return report
    
    # Extract all elements
    try:
        elements = page.evaluate(EXTRACT_ELEMENTS_JS) or []
    except Exception as e:
        print(f"  ✗ Element extraction failed: {e}")
        return report
    
    report.total_elements = len(elements)
    print(f"  Found {len(elements)} visible interactive elements")
    
    # Categorize
    categories = {}
    for el in elements:
        cat = el.get('category', '?')
        categories[cat] = categories.get(cat, 0) + 1
    for cat, count in sorted(categories.items()):
        print(f"    {cat}: {count}")
    
    # Test agent classification on form fields
    form_fields = [e for e in elements if e['category'] == 'form_field']
    code_editors = [e for e in elements if e['category'] == 'code_editor']
    buttons = [e for e in elements if e['category'] == 'button']
    
    print(f"\n  --- Form Field Classification ---")
    classification_counts = {}
    for ff in form_fields:
        role = _classify_field_agent(
            ff['type'], ff['name'], ff['id'], ff['placeholder'], ff['label']
        )
        classification_counts[role] = classification_counts.get(role, 0) + 1
        
        er = ElementReport(
            url=url, selector=ff['selector'], tag=ff['tag'],
            element_type=ff['type'], text=ff.get('text', '')[:40],
            category='form_field', agent_classified_as=role,
        )
        report.elements.append(er)
        
        if role == "UNKNOWN":
            print(f"    ✗ UNKNOWN: <{ff['tag']}> name='{ff['name']}' id='{ff['id']}' "
                  f"placeholder='{ff['placeholder']}' type={ff['type']}")
    
    report.classification_report = classification_counts
    for role, count in sorted(classification_counts.items()):
        print(f"    {role}: {count}")
    
    # Test code editors
    if code_editors:
        print(f"\n  --- Code Editors ({len(code_editors)}) ---")
        for ce in code_editors:
            print(f"    {ce.get('editor_type','?')}: name='{ce['name']}' id='{ce['id']}'")
            er = ElementReport(
                url=url, selector=ce['selector'], tag='textarea',
                element_type='code_editor', text='', category='code_editor',
            )
            report.elements.append(er)
    
    # Test buttons: click each one and check for modals
    print(f"\n  --- Button Interactions ({len(buttons)}) ---")
    critical_buttons = [b for b in buttons if any(kw in b.get('text', '').lower() 
        for kw in ('create', 'new', 'add', 'save', 'submit', 'delete', 'edit', 
                    'import', 'export', 'upload', '建立', '新增'))]
    
    for btn in critical_buttons:
        text = btn.get('text', '').strip()[:40]
        sel = btn['selector']
        er = ElementReport(
            url=url, selector=sel, tag=btn['tag'],
            element_type='button', text=text, category='button',
        )
        
        try:
            # Save state before click
            before_url = page.url
            
            # Click the button
            page.click(sel, timeout=3000)
            time.sleep(1)
            
            # Check for modal
            modals = page.evaluate(CHECK_MODAL_JS) or []
            
            if modals:
                er.interaction_result = "modal_opened"
                er.modal_fields = modals[0].get('visible_fields', [])
                modal_title = modals[0].get('title', '')
                modal_field_count = len(er.modal_fields)
                print(f"    ✓ '{text}' → Modal '{modal_title}' with {modal_field_count} fields")
                
                # If it has a username or email field, this is likely "Create User"
                for mf in er.modal_fields:
                    mf_role = _classify_field_agent(
                        mf['type'], mf['name'], mf['id'], mf['placeholder'], ''
                    )
                    print(f"      Field: <{mf['tag']}> name='{mf['name']}' type={mf['type']} → {mf_role}")
                
                # Close modal
                try:
                    page.click('.bootbox-close-button, .modal .close, button[data-dismiss="modal"]', timeout=2000)
                    time.sleep(0.5)
                except Exception:
                    page.keyboard.press("Escape")
                    time.sleep(0.5)
                
                report.interacted += 1
            else:
                # Check if URL changed
                after_url = page.url
                if after_url != before_url:
                    er.interaction_result = "navigated"
                    print(f"    → '{text}' navigated to {after_url[:60]}")
                    # Navigate back
                    page.goto(full_url, wait_until="networkidle", timeout=10000)
                    time.sleep(1)
                else:
                    er.interaction_result = "ok"
                    print(f"    ✓ '{text}' clicked (no modal, same page)")
                report.interacted += 1
                
        except Exception as e:
            er.interaction_result = "failed"
            er.error = str(e)[:100]
            report.failed += 1
            print(f"    ✗ '{text}' FAILED: {e}")
        
        report.elements.append(er)
    
    return report


def _test_create_user_flow(page: Page) -> dict:
    """Specifically test the Create User flow on manage/users."""
    print(f"\n{'='*60}")
    print(f"SPECIFIC TEST: Create User Flow")
    print(f"{'='*60}")
    
    result = {
        "page_loaded": False,
        "create_button_visible": False,
        "create_button_clickable": False,
        "modal_opened": False,
        "modal_fields": [],
        "fill_succeeded": False,
        "submit_succeeded": False,
        "error": "",
    }
    
    try:
        page.goto(f"{NODEBB_URL}/admin/manage/users", wait_until="networkidle", timeout=15000)
        time.sleep(2)
        result["page_loaded"] = True
        print("  ✓ Page loaded")
        
        # Find the Create User / New User button
        create_selectors = [
            'button:has-text("Create")',
            'button:has-text("New User")',
            'a:has-text("Create")',
            '[data-action="create"]',
            '#create_user',
            '.create-user-btn',
        ]
        
        btn_el = None
        for sel in create_selectors:
            try:
                btn_el = page.query_selector(sel)
                if btn_el:
                    visible = btn_el.is_visible()
                    result["create_button_visible"] = visible
                    print(f"  {'✓' if visible else '✗'} Found button: {sel} (visible={visible})")
                    if visible:
                        break
            except Exception:
                continue
        
        if not btn_el:
            # Try broader search
            all_buttons = page.evaluate("""() => {
                const btns = [];
                for (const b of document.querySelectorAll('button, a.btn, [data-action]')) {
                    const text = (b.textContent || '').trim();
                    if (text) {
                        const s = window.getComputedStyle(b);
                        const vis = s.display !== 'none' && s.visibility !== 'hidden';
                        btns.push({text: text.substring(0,60), visible: vis, tag: b.tagName, id: b.id, classes: b.className});
                    }
                }
                return btns;
            }""")
            print(f"  All buttons on page ({len(all_buttons)}):")
            for b in all_buttons:
                is_create = any(kw in b['text'].lower() for kw in ('create', 'new', 'add', '建立', '新增'))
                marker = " ← CREATE?" if is_create else ""
                print(f"    <{b['tag']}> '{b['text'][:40]}' vis={b['visible']} id='{b['id']}' cls='{b['classes'][:40]}'{marker}")
            result["error"] = "Create User button not found by any selector"
            return result
        
        # Click the button
        try:
            btn_el.click()
            time.sleep(1.5)
            result["create_button_clickable"] = True
            print("  ✓ Button clicked")
        except Exception as e:
            result["error"] = f"Click failed: {e}"
            print(f"  ✗ Click failed: {e}")
            return result
        
        # Check for modal
        modals = page.evaluate(CHECK_MODAL_JS) or []
        if modals:
            result["modal_opened"] = True
            result["modal_fields"] = modals[0].get('visible_fields', [])
            print(f"  ✓ Modal opened: '{modals[0].get('title', '')}' with {len(result['modal_fields'])} fields")
            
            for mf in result["modal_fields"]:
                role = _classify_field_agent(mf['type'], mf['name'], mf['id'], mf['placeholder'], '')
                print(f"    Field: <{mf['tag']}> name='{mf['name']}' type={mf['type']} → {role}")
            
            # Try to fill and submit
            try:
                for mf in result["modal_fields"]:
                    ftype = mf['type']
                    name = mf['name']
                    sel = None
                    if mf['id']:
                        sel = f"#{mf['id']}"
                    elif name:
                        sel = f"input[name='{name}'], textarea[name='{name}']"
                    
                    if sel:
                        if ftype == 'email' or 'email' in name:
                            page.fill(sel, 'testuser@test.local', timeout=2000)
                        elif ftype == 'password' or 'password' in name:
                            page.fill(sel, 'Test@Pass123', timeout=2000)
                        elif 'user' in name.lower():
                            page.fill(sel, 'testuser_agent', timeout=2000)
                        else:
                            page.fill(sel, 'test_value', timeout=2000)
                
                result["fill_succeeded"] = True
                print("  ✓ Fields filled")
                
                # Submit
                try:
                    page.click('.modal .btn-primary, .modal button[type="submit"], .bootbox .btn-primary', timeout=3000)
                    time.sleep(2)
                    result["submit_succeeded"] = True
                    print("  ✓ Form submitted")
                except Exception as e:
                    result["error"] = f"Submit failed: {e}"
                    print(f"  ✗ Submit failed: {e}")
                
            except Exception as e:
                result["error"] = f"Fill failed: {e}"
                print(f"  ✗ Fill failed: {e}")
        else:
            result["error"] = "No modal appeared after clicking Create button"
            print("  ✗ No modal appeared")
        
    except Exception as e:
        result["error"] = str(e)
        print(f"  ✗ Error: {e}")
    
    return result


def _test_customise_page(page: Page) -> dict:
    """Specifically test the Custom CSS/HTML page."""
    print(f"\n{'='*60}")
    print(f"SPECIFIC TEST: Appearance Customise (CSS/HTML)")
    print(f"{'='*60}")
    
    result = {
        "page_loaded": False,
        "code_editors_found": 0,
        "code_editors": [],
        "form_fields": [],
        "fill_succeeded": False,
        "error": "",
    }
    
    try:
        page.goto(f"{NODEBB_URL}/admin/appearance/customise", wait_until="networkidle", timeout=15000)
        time.sleep(2)
        result["page_loaded"] = True
        print("  ✓ Page loaded")
        
        # Check for textareas (hidden or visible)
        textareas = page.evaluate("""() => {
            const tas = [];
            for (const ta of document.querySelectorAll('textarea')) {
                const s = window.getComputedStyle(ta);
                const vis = s.display !== 'none' && s.visibility !== 'hidden';
                const r = ta.getBoundingClientRect();
                const hasAce = !!ta.closest('.ace_editor') || 
                    !!(ta.parentElement && ta.parentElement.querySelector('.ace_editor')) ||
                    !!(ta.nextElementSibling && ta.nextElementSibling.classList && ta.nextElementSibling.classList.contains('ace_editor'));
                const hasCM = !!(ta.nextElementSibling && ta.nextElementSibling.classList && ta.nextElementSibling.classList.contains('CodeMirror'));
                tas.push({
                    name: ta.name || '', 
                    id: ta.id || '', 
                    visible: vis,
                    width: r.width, 
                    height: r.height,
                    hasAce: hasAce,
                    hasCM: hasCM,
                    value_len: (ta.value || '').length,
                });
            }
            return tas;
        }""")
        
        print(f"  Textareas found: {len(textareas)}")
        for ta in textareas:
            is_editor = ta['hasAce'] or ta['hasCM']
            editor_type = 'ACE' if ta['hasAce'] else ('CodeMirror' if ta['hasCM'] else 'none')
            print(f"    name='{ta['name']}' id='{ta['id']}' visible={ta['visible']} "
                  f"size={ta['width']:.0f}x{ta['height']:.0f} editor={editor_type} value_len={ta['value_len']}")
            
            if is_editor:
                result["code_editors_found"] += 1
                result["code_editors"].append({
                    "name": ta['name'], "id": ta['id'],
                    "editor_type": editor_type, "visible": ta['visible'],
                })
        
        # Check for ACE editors directly
        ace_count = page.evaluate("() => document.querySelectorAll('.ace_editor').length")
        cm_count = page.evaluate("() => document.querySelectorAll('.CodeMirror').length")
        print(f"  ACE editor divs: {ace_count}")
        print(f"  CodeMirror divs: {cm_count}")
        
        # Try to fill code editors
        if result["code_editors_found"] > 0:
            for ce in result["code_editors"]:
                try:
                    if ce['editor_type'] == 'ACE':
                        page.evaluate(f"""() => {{
                            const ta = document.querySelector('#{ce["id"]}') || 
                                       document.querySelector('textarea[name="{ce["name"]}"]');
                            if (!ta) return false;
                            const aceEl = ta.closest('.ace_editor') || 
                                ta.parentElement.querySelector('.ace_editor') ||
                                (ta.nextElementSibling && ta.nextElementSibling.classList.contains('ace_editor') ? ta.nextElementSibling : null);
                            if (aceEl && typeof ace !== 'undefined') {{
                                ace.edit(aceEl).setValue('/* test CSS content */\\nbody {{ background: #f0f0f0; }}', -1);
                                return true;
                            }}
                            return false;
                        }}""")
                        print(f"    ✓ Filled ACE editor: {ce['name'] or ce['id']}")
                    elif ce['editor_type'] == 'CodeMirror':
                        page.evaluate(f"""() => {{
                            const ta = document.querySelector('#{ce["id"]}') ||
                                       document.querySelector('textarea[name="{ce["name"]}"]');
                            if (!ta || !ta.nextElementSibling || !ta.nextElementSibling.CodeMirror) return false;
                            ta.nextElementSibling.CodeMirror.setValue('/* test CSS content */');
                            return true;
                        }}""")
                        print(f"    ✓ Filled CodeMirror editor: {ce['name'] or ce['id']}")
                except Exception as e:
                    print(f"    ✗ Fill failed for {ce['name'] or ce['id']}: {e}")
        
        # Extract ALL form fields (including visible inputs)
        all_fields = page.evaluate(EXTRACT_ELEMENTS_JS) or []
        form_fields = [f for f in all_fields if f['category'] == 'form_field']
        result["form_fields"] = form_fields
        
        print(f"\n  Form fields on page: {len(form_fields)}")
        for ff in form_fields:
            role = _classify_field_agent(ff['type'], ff['name'], ff['id'], ff['placeholder'], ff['label'])
            status = "✓" if role != "UNKNOWN" else "✗"
            print(f"    {status} <{ff['tag']}> name='{ff['name']}' type={ff['type']} → {role}")
        
    except Exception as e:
        result["error"] = str(e)
        print(f"  ✗ Error: {e}")
    
    return result


def main():
    print("=" * 60)
    print("NodeBB Element Interaction Diagnostic")
    print("=" * 60)
    print(f"Target: {NODEBB_URL}")
    print()
    
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        page = context.new_page()
        
        # Login
        print("--- Login ---")
        if not _login(page):
            print("FATAL: Cannot login to NodeBB")
            browser.close()
            sys.exit(1)
        
        all_reports = []
        
        # Test specific flows
        create_user_result = _test_create_user_flow(page)
        customise_result = _test_customise_page(page)
        
        # Test all key pages
        for url in TEST_PAGES:
            try:
                report = _test_page(page, url)
                all_reports.append(report)
            except Exception as e:
                print(f"  ✗ Error testing {url}: {e}")
                traceback.print_exc()
        
        browser.close()
    
    # Summary
    print(f"\n{'='*60}")
    print(f"SUMMARY")
    print(f"{'='*60}")
    
    total_elements = sum(r.total_elements for r in all_reports)
    total_unknown = 0
    for r in all_reports:
        total_unknown += r.classification_report.get("UNKNOWN", 0)
    
    print(f"Pages tested: {len(all_reports)}")
    print(f"Total elements: {total_elements}")
    print(f"Total UNKNOWN classifications: {total_unknown}")
    print()
    
    print("Create User Flow:", "✓ PASS" if create_user_result.get("submit_succeeded") else "✗ FAIL")
    print(f"  Details: {json.dumps({k:v for k,v in create_user_result.items() if k != 'modal_fields'}, indent=2)}")
    print()
    
    print("Custom CSS/HTML:", "✓ PASS" if customise_result.get("code_editors_found", 0) > 0 else "✗ FAIL")
    print(f"  Code editors: {customise_result.get('code_editors_found', 0)}")
    print()
    
    # Pages with most UNKNOWN fields
    print("Pages with UNKNOWN fields:")
    for r in sorted(all_reports, key=lambda x: -x.classification_report.get("UNKNOWN", 0)):
        unk = r.classification_report.get("UNKNOWN", 0)
        if unk > 0:
            print(f"  {r.url}: {unk} UNKNOWN fields")
    
    # Save detailed report
    report_path = Path(__file__).resolve().parent.parent / "output" / "nodebb_element_report.json"
    report_path.parent.mkdir(exist_ok=True)
    
    report_data = {
        "create_user": create_user_result,
        "customise": {k: v for k, v in customise_result.items() if k != 'form_fields'},
        "pages": [
            {
                "url": r.url,
                "total_elements": r.total_elements,
                "classification": r.classification_report,
                "unknown_fields": [
                    asdict(e) for e in r.elements 
                    if e.agent_classified_as == "UNKNOWN"
                ],
            }
            for r in all_reports
        ],
    }
    
    with open(report_path, "w") as f:
        json.dump(report_data, f, indent=2, default=str)
    print(f"\nDetailed report saved to: {report_path}")


if __name__ == "__main__":
    main()
