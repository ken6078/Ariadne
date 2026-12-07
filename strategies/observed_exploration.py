"""Bounded local exploration of observed creation controls and unfinished forms.

Runs only under the automatic runtime's explicit write permit. No routes,
application selectors, resource names or success facts are configured here.
"""
import os
import re
import uuid

from core.automatic_workflows import descriptor
from core.observed_readback import origin
from core.workflow_objects import ReplayPermit, digest


def explore_observed_controls(ctx):
    owner = getattr(ctx.runtime.browser, 'page_objects', None)
    automatic = getattr(owner, 'automatic', None)
    if automatic is None:
        return None
    page = ctx.runtime.browser.page
    allowed = os.getenv('PO_AUTO_REPLAY_ORIGIN', '')
    if allowed != origin(page.url):
        return None
    try:
        ReplayPermit(digest(allowed), isolated=os.getenv('PO_AUTO_REPLAY_ISOLATED') == '1',
                     authorized_task=os.getenv('PO_AUTO_REPLAY_AUTHORIZED') == '1').check(digest(allowed))
    except ValueError:
        return None
    automatic.flush()
    state = getattr(ctx, '_observed_control_tasks', None)
    if state is None:
        state = ctx._observed_control_tasks = {'opened': set(), 'submitted': set(), 'events': []}
    route = page.url
    # Complete a simple local form before page-level similarity/cooldown rules.
    for root in page.locator('form:visible,[role="dialog"]:visible,[aria-modal="true"]:visible').all():
        fields = root.locator('input:visible,textarea:visible,select:visible')
        if fields.count() != 1:
            continue
        field = fields.first
        try:
            binding = descriptor(field)
            if binding['contract']['type'] not in {'', 'text', 'textarea', 'search'}:
                continue
            buttons = root.locator('button:visible,input[type="submit"]:visible')
            submits = [b for b in buttons.all() if b.is_enabled() and (
                b.get_attribute('type') == 'submit' or
                re.match(r'^(add|create|save|submit)\b', b.inner_text().strip(), re.I))]
            if len(submits) != 1:
                continue
            key = digest([allowed, binding, descriptor(submits[0])])
            if key in state['submitted']:
                continue
            # Record before acting: uncertain writes must never be submitted twice.
            state['submitted'].add(key)
            state['events'].append({'kind': 'form-attempt', 'key': key})
            field.fill('Agent ' + uuid.uuid4().hex[:12])
            submits[0].click()
            automatic.flush()
            return True
        except Exception:
            continue
    if automatic.pending and automatic.pending['values']:
        return None
    # New entry controls get one bounded attempt, regardless of route pressure.
    for control in page.locator('button:visible,[role="button"]:visible,a:visible').all():
        try:
            if control.get_attribute('type') == 'submit' or control.evaluate(
                    "e=>!!e.closest('form')?.querySelector('input,textarea,select')"):
                continue
            text = (control.inner_text() or control.get_attribute('aria-label') or '').strip()
            if not re.match(r'^(add|create|new)\b', text, re.I) or len(text) > 80:
                continue
            binding = descriptor(control)
            key = digest([allowed, binding])
            if key in state['opened'] or not control.is_enabled():
                continue
            state['opened'].add(key)
            state['events'].append({'kind': 'entry-attempt', 'key': key})
            control.click()
            return True
        except Exception:
            continue
    return None
