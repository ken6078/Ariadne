"""Runtime compatibility and causal failure policy, independent of PO generation.

Compatibility admits a *validated attempt*, never substitutes for postconditions.
Only passive shape additions and explicitly equivalent ARIA containers are relaxed.
"""
from collections import Counter
from dataclasses import dataclass
from enum import Enum
import hashlib
import json
import re


class Compatibility(str, Enum):
    COMPATIBLE = 'compatible'
    ADAPTABLE = 'adaptable'
    TEMPORARY = 'temporarily_failed'
    INCOMPATIBLE = 'incompatible'


class Failure(str, Enum):
    LOCATOR = 'locator_binding_failure'
    OPTION = 'missing_required_option'
    BROWSER = 'browser_execution_failure'
    PARTIAL = 'partial_execution_failure'
    POSTCONDITION = 'postcondition_failure'
    APPLICATION = 'application_network_failure'
    SEMANTIC = 'semantic_incompatibility'
    UNCERTAIN = 'persistence_uncertain'


@dataclass(frozen=True)
class Match:
    classification: Compatibility
    evidence: dict

    @property
    def allowed(self):
        return self.classification in (Compatibility.COMPATIBLE, Compatibility.ADAPTABLE)


def normalized_name(value):
    # Formatting equivalence only. Arbitrary synonyms require fresh learning.
    return ' '.join(re.findall(r'\w+', value.casefold()))


def compare_features(recorded, live):
    if recorded == live:
        return Match(Compatibility.COMPATIBLE, {'exact': True})
    changes = {k: [recorded.get(k), live.get(k)] for k in recorded.keys() | live.keys()
               if recorded.get(k) != live.get(k)}
    for key, (old, new) in changes.items():
        if key == 'semantic_label' and normalized_name(old or '') == normalized_name(new or ''):
            continue
        if key == 'role' and {old, new} <= {'dialog', 'menu', 'listbox'}:
            continue
        if key in ('shape', 'option_shapes'):
            a, b = Counter(old or []), Counter(new or [])
            # Existing controls cannot disappear; added interactive roles/tags reject.
            extras = list((b-a).elements()) + list((a-b).elements())
            if extras and all(x.split(':')[0] in {'span', 'div', 'p', 'small'}
                              and (':' not in x or x.endswith(':')) for x in extras):
                continue
        return Match(Compatibility.INCOMPATIBLE, {'changes': changes, 'rejected_signal': key})
    return Match(Compatibility.ADAPTABLE, {'changes': changes, 'requires_live_validation': True})


def context_key(page, component, features, parameter=''):
    # Context is never a raw URL, user parameter or selector in the repository.
    return hashlib.sha256(json.dumps([page, component, features, parameter], sort_keys=True).encode()).hexdigest()


def classify_failure(actions, exception=None):
    if any(any(r.get('failed') or r.get('status', 0) >= 400 for r in a.get('api_evidence', []))
           or a.get('application_failure') for a in actions):
        return Failure.APPLICATION
    if exception is not None:
        if isinstance(exception, SemanticMismatch):
            return Failure.SEMANTIC
        if isinstance(exception, (ValueError, LookupError)):
            return Failure.LOCATOR
        return Failure.PARTIAL if any(a.get('validated') for a in actions) else Failure.BROWSER
    for a in actions:
        if not a.get('execution_success'):
            return Failure.PARTIAL if any(x.get('validated') for x in actions[:actions.index(a)]) else Failure.BROWSER
        if not a.get('validated'):
            after = a.get('after') or {}
            if a.get('binding', {}).get('kind') == 'anchor' and after.get('open') and after.get('option_matches') == 0:
                return Failure.OPTION
            return Failure.POSTCONDITION
    return Failure.POSTCONDITION


class SemanticMismatch(ValueError):
    pass


def persistence_outcome(driver, actions):
    """Optional application adapter returns verified/failed/uncertain.

    A 2xx response alone cannot establish durable persistence. No database oracle
    is used here. Local DOM-only operations retain their UI contract; any observed
    mutation request needs explicit correlated application acknowledgement.
    """
    mutation = any(r.get('method', '').upper() in {'POST', 'PUT', 'PATCH', 'DELETE'}
                   for a in actions for r in a.get('api_evidence', []))
    if any(a.get('application_failure') or any(r.get('failed') or r.get('status', 0) >= 400
           for r in a.get('api_evidence', [])) for a in actions):
        return 'failed'
    verifier = getattr(driver, 'po_persistence_evidence', None)
    if verifier:
        try:
            result = verifier(actions)
        except Exception:
            return 'uncertain'
        return result if result in {'verified', 'failed', 'uncertain'} else 'uncertain'
    return 'uncertain' if mutation else 'ui_only'


class NetworkEvidence:
    """Operation-scoped metadata also covers memory callbacks bypassing recorder."""
    def __init__(self, page):
        self.page, self.requests = page, []

    def response(self, response):
        self.requests.append(dict(method=response.request.method, status=response.status, failed=False))

    def failed(self, request):
        self.requests.append(dict(method=request.method, status=0, failed=True))

    def __enter__(self):
        self.page.on('response', self.response)
        self.page.on('requestfailed', self.failed)
        return self

    def __exit__(self, *exc):
        self.page.remove_listener('response', self.response)
        self.page.remove_listener('requestfailed', self.failed)
