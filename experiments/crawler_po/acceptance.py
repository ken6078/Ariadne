"""Cross-check source, qualification and natural reuse for distinct functions."""
import json
from pathlib import Path


def assess(phase):
    phase = Path(phase)
    report = json.loads((phase / 'result.json').read_text())
    worker = report.get('worker', {})
    path = phase / 'po/repository.json'
    entries = json.loads(path.read_text()).values() if path.exists() else []
    workflows = [e for e in entries if e['definition'].get('component_type') == 'workflow']

    def evidence(trace_id, po_id=None, natural=False):
        if not isinstance(trace_id, str) or Path(trace_id).name != trace_id:
            return False
        try:
            selected = json.loads((phase / 'po/automatic' / (trace_id + '.json')).read_text())
            trace = json.loads((phase / 'po/traces' / (trace_id + '.json')).read_text())
        except (OSError, ValueError):
            return False
        actions = trace.get('actions', [])
        ids = [a.get('id') for a in actions]
        receipt = selected.get('receipt') or {}
        business = bool(ids) and any(
            e.get('kind') == 'business' and e.get('phase') == 'after' and e.get('value') is True
            and e.get('covers') == ids and e.get('action_ref') == ids[-1]
            for e in trace.get('evidence', []))
        valid = (business and all(a.get('execution_success') is True for a in actions)
                 and receipt.get('fresh_read') is True and receipt.get('acknowledged_id_matches') is True)
        if natural:
            valid = valid and selected.get('selection') in {
                'ordinary-planner-observed-prefix', 'planner-visible-learned-workflow'} and (
                selected.get('po_id') == po_id and selected.get('completed') is True)
        else:
            valid = valid and selected.get('status') == 'generated' and po_id in selected.get('generated_ids', [])
        return bool(valid)

    functions = {}
    seen = set()
    for entry in workflows:
        po = entry['definition']; po_id = po.get('id')
        contract = entry.get('automatic_contract', {})
        # Group by observed result collection and operation, never model naming,
        # parameter values, route IDs or the number of generated definitions.
        collection = contract.get('collection')
        if not collection or contract.get('version') != 'observed-create/1':
            continue
        key = 'create:' + collection
        row = functions.setdefault(key, dict(po_ids=[], source_traces=[], validation_traces=[], reuse_traces=[]))
        row['po_ids'].append(po_id)
        source = po.get('source_trace_id')
        sources = set(entry.get('generation_history', [])) | {source}
        sources = {s for s in sources if evidence(s, po_id)}
        if not sources:
            continue
        row['source_traces'].extend(sorted(sources))
        validations = [v for v in entry.get('validation_history', []) if
                       v.get('kind') == 'validation' and v.get('success') is True
                       and v.get('source_trace_id') not in sources
                       and evidence(v.get('source_trace_id'), po_id, natural=True)]
        row['validation_traces'].extend(v['source_trace_id'] for v in validations)
        for reuse in entry.get('reuse_history', []):
            trace_id = reuse.get('evidence', {}).get('source_trace_id')
            reuse_source = reuse.get('source_trace_id')
            if (reuse_source not in sources or trace_id in seen or trace_id in sources
                    or not reuse.get('success')):
                continue
            qualified = any(v.get('context') == reuse.get('context') and
                            v.get('time', float('inf')) < reuse.get('time', 0) and
                            v['source_trace_id'] != trace_id for v in validations)
            if qualified and evidence(trace_id, po_id, natural=True):
                seen.add(trace_id); row['reuse_traces'].append(trace_id)
    qualified = sum(bool(r['source_traces'] and r['validation_traces'] and r['reuse_traces']) for r in functions.values())
    successful = sum(e.get('successes', 0) for e in workflows)
    verified = sum(e['definition'].get('lifecycle', {}).get('status') == 'replay-verified' for e in workflows)
    reasons = []
    if report.get('exit_code') != 0 or report.get('timed_out') or worker.get('error_type'):
        reasons.append('crawler-did-not-complete-cleanly')
    if not report.get('no_prescribed_workflows'):
        reasons.append('prescribed-workflows-not-eligible')
    if not worker.get('counters', {}).get('observations', 0): reasons.append('no-natural-observations')
    if not workflows: reasons.append('no-workflow-generated-from-natural-exploration')
    if not verified: reasons.append('no-naturally-validated-workflow')
    if not seen: reasons.append('no-natural-successful-workflow-reuse')
    if qualified < 2: reasons.append('fewer-than-two-independently-reused-business-functions')
    if not worker.get('counters', {}).get('workflow_generation_requests', 0):
        reasons.append('no-natural-workflow-generation-request')
    return dict(passed=not reasons, reasons=reasons, workflow_definitions=len(workflows),
                verified_workflows=verified, successful_workflow_reuses=successful,
                corroborated_natural_reuses=len(seen), independently_reused_functions=qualified,
                functions=functions, po_generation_requests=worker.get('counters', {}).get('workflow_generation_requests', 0),
                information_profile=report.get('profile'))
