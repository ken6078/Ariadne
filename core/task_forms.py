"""Live semantic task bindings, independent of PO contracts and matching.

These helpers choose controls from the current DOM. They neither compare learned
structures nor validate PO transitions. Completion belongs to application oracles.
"""
import uuid
from contextlib import contextmanager
from urllib.parse import urlsplit
from agent_framework import ActionCommand
from core.live_semantics import accessible_evidence, SnapshotParseError, SOURCE_REFERENCE
from core.semantic_identity import canonical_semantic_name


def forms(page):
    candidates = page.locator('form:visible')
    dialogs = page.locator('[role="dialog"] form:visible')
    if dialogs.count():
        candidates = dialogs
    return [candidates.nth(i) for i in range(candidates.count())
            if candidates.nth(i).locator('input:visible,textarea:visible,select:visible').count()
            and candidates.nth(i).locator('button[type="submit"]').count()]


def root(page):
    found = forms(page)
    if len(found) != 1:
        raise ValueError('Missing or ambiguous task form')
    return found[0]


def inventory(page):
    found = forms(page)
    if not found:
        return []
    scope = root(page)
    fields = scope.locator('input:visible,textarea:visible,select:visible').locator('xpath=self::*[not(ancestor::*[@aria-haspopup])]')
    return [(fields.nth(i), fields.nth(i).evaluate('''e => ({
      label:e.getAttribute('aria-label') || (e.labels?.length===1?e.labels[0].textContent.trim():'') ||
      e.closest('label')?.textContent.trim() || e.getAttribute('placeholder') ||
      e.previousElementSibling?.textContent.trim() || e.name || '',
      type:e.type || '',disabled:e.disabled,readonly:e.readOnly || false})'''))
      for i in range(fields.count())]


def button(page, label, opened=True, *, context=None, evidence=None, canonical=False):
    """Bind one accessible control, with explicit local resource ownership.

    Candidate enumeration never decides priority. An owner must contain exactly
    one candidate; evidence on a common page ancestor cannot disambiguate siblings.
    Context comes from the task, never from a learned recipe or PO repository.
    """
    context = context or {}
    scope = root(page) if opened else page
    live = []
    parsing_errors = []
    accessibility_candidates = []
    if canonical:
        # Enumerate role-eligible controls, then compare actual accessible names.
        # Title and visible text are retained as independent evidence only.
        candidates = []
        for ordinal, item in enumerate(scope.get_by_role('button').and_(page.locator(':visible')).all()):
            try:
                info = accessible_evidence(item)
            except SnapshotParseError as error:
                parsing_errors.append(dict(candidate=ordinal, snapshot=error.snapshot,
                                           diagnostics=error.diagnostics))
                continue
            accessibility_candidates.append(dict(candidate=ordinal, **info))
            if (info['accessible_role'] == 'button' and info['raw_accessible_name']
                    and not info['title_only_name']
                    and info['canonical_identity'] == canonical_semantic_name(label)):
                candidates.append(item)
                live.append(info)
    else:
        candidates = scope.get_by_role('button', name=label, exact=True).and_(page.locator(':visible')).all()
    handles = [candidate.element_handle() for candidate in candidates]
    record = dict(adapter='live-semantic-v2', role='button', name=label, opened=opened,
                  url=page.url, context=context, candidates=[], selected=None)
    if canonical:
        record.update(source_reference=SOURCE_REFERENCE.get(), raw_source_label=label,
                      canonical_identity=canonical_semantic_name(label), discovery='canonical-live-accessibility',
                      parsing_errors=parsing_errors, accessibility_candidates=accessibility_candidates)
    selected = []
    expected = context.get('start_url')
    current = urlsplit(page.url)
    required = urlsplit(expected) if expected else None
    page_matches = not required or (current.scheme, current.netloc, current.path.rstrip('/')) == (
        required.scheme, required.netloc, required.path.rstrip('/'))
    owner_required = bool(context.get('owner_href') or context.get('region_name')) and not opened
    for index, candidate in enumerate(candidates):
        details = candidate.evaluate(r'''(e, args) => {
          const visible = n => !!n.getClientRects().length && getComputedStyle(n).visibility !== 'hidden';
          const text = n => (n.innerText || '').replace(/\s+/g,' ').trim();
          const name = n => n.getAttribute('aria-label') ||
            (n.getAttribute('aria-labelledby') || '').split(/\s+/).map(id=>document.getElementById(id)?.textContent || '').join(' ').trim();
          const ancestors=[];
          for(let n=e.parentElement;n && n!==document.body && n!==document.documentElement;n=n.parentElement){
            const count=args.candidates.filter(c=>n.contains(c)).length;
            const links=[...n.querySelectorAll('a[href]')].filter(visible).map(a=>({href:new URL(a.href).pathname,name:text(a)||a.title}));
            const description=text(n);
            const region=name(n);
            const owns=count===1 &&
              (!args.context.owner_href || links.some(a=>a.href===args.context.owner_href)) &&
              (!args.context.owner_description || description.includes(args.context.owner_description)) &&
              (!args.context.region_name || region===args.context.region_name);
            ancestors.push({tag:n.tagName.toLowerCase(),role:n.getAttribute('role'),region,
              headings:[...n.querySelectorAll('h1,h2,h3,h4,h5,h6,[role=heading]')].filter(visible).map(text),
              description:description.slice(0,1500),links,candidate_count:count,owns});
          }
          return {html:e.outerHTML,ancestors};
        }''', dict(candidates=handles, context=context))
        allowed = page_matches and (not owner_required or any(a['owns'] for a in details['ancestors']))
        if canonical:
            details.update(live[index])
            allowed = allowed and candidate.is_enabled()
        details.update(candidate=index, eligible=allowed)
        record['candidates'].append(details)
        if allowed:
            selected.append((index, candidate))
    if parsing_errors:
        record['reason'] = 'unresolved-accessibility-candidates'
    elif len(selected) == 1:
        (index, target), = selected
        record.update(selected=index, reason='unique-local-resource-owner' if owner_required else 'unique-visible-role-and-name')
    else:
        record['reason'] = 'page-precondition-mismatch' if not page_matches else 'missing-or-ambiguous-owner'
    if evidence is not None:
        evidence.append(record)
    if parsing_errors:
        raise ValueError('Unresolved accessibility candidates: '+str(parsing_errors))
    if len(selected) != 1:
        raise ValueError('Missing or ambiguous task button: '+label)
    if canonical:
        # Preserve the exact live name and pin the selected DOM node. A locator
        # whose enumeration index changes must never silently select a sibling.
        exact = scope.get_by_role('button', name=live[index]['raw_accessible_name'], exact=True)
        pinned = target.and_(exact).element_handle()
        if pinned is None or not pinned.is_enabled():
            raise ValueError('Live candidate changed during binding')
        record['live_locator'] = dict(role='button', name=live[index]['raw_accessible_name'], exact=True)
        return pinned
    return target


@contextmanager
def shared_bindings(page, context, evidence):
    """Use the task binder for existing PO replay's control lookup as well.

    Only the lookup boundary is adapted for this synchronous task invocation.
    PO candidate search, comparison, recording and completion remain untouched.
    Learned opener class/shape features are deliberately not used for binding.
    """
    import core.form_objects as po_forms
    previous_button, previous_field = po_forms.button, po_forms.field
    def resolve_button(target_page, label, opened=True, features=None):
        if target_page is not page:
            raise ValueError('Task binding page mismatch')
        return button(page, label, opened, context=context, evidence=evidence, canonical=True)
    def resolve_field(target_page, label):
        if target_page is not page:
            raise ValueError('Task binding page mismatch')
        matches = [target for target, info in inventory(page) if info['label'] == label]
        if len(matches) != 1:
            raise ValueError('Missing or ambiguous task field: '+label)
        target, = matches
        return target
    po_forms.button, po_forms.field = resolve_button, resolve_field
    try:
        yield
    finally:
        po_forms.button, po_forms.field = previous_button, previous_field


def dispatch(driver, goal, action, target, value=None, key=None, steps=None):
    token = uuid.uuid4().hex
    target.evaluate('(e,t)=>e.setAttribute("data-task-binding",t)', token)
    selector = '[data-task-binding="'+token+'"]'
    params = dict(selector=selector, commit_events=False)
    if value is not None: params['value'] = value
    if key is not None: params['key'] = key
    if steps is not None: params['steps'] = steps
    try:
        result = driver.execute(ActionCommand(goal, action, params))
        extra=getattr(result,'extra',{}) or {}
        if not result.success or steps is not None and (extra.get('step_errors') or extra.get('has_api_failure')):
            raise RuntimeError('Task action failed: '+str(result.error or extra.get('step_errors')))
        return result
    finally:
        driver.page.locator(selector).evaluate_all('(es)=>es.forEach(e=>e.removeAttribute("data-task-binding"))')
