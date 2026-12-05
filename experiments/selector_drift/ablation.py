"""Shadow semantic-gate ablations on retained real-DOM probes; never perform actions."""
import argparse
import copy
from collections import Counter
from pathlib import Path
from types import SimpleNamespace
from core.po_context import compare_features, normalized_name
from experiments.selector_drift.analyze import read
from experiments.selector_drift.runtime import ContextAwarePOv2
from experiments.selector_drift.worker import VALID
from experiments.po_reuse.evaluate import write


def run(root):
    rows=read(root/'runs.json');decisions=[]
    for r in rows:
        if r['group']!='D':continue
        d=root/r['scenario']/f"trial-{r['trial']}"/'D'
        repo=read(d/'Alpha-repository.json');po=next(iter(repo.values()))['definition']
        contracts=read(d/'po/v2-semantic-contracts.json');old=contracts[po['source_trace_id']]
        traces=[read(p) for p in (d/'po/traces').glob('*.json')]
        replay=next(t for t in traces if t.get('replay'))
        opened=replay['actions'][0]['after'];live=opened.get('semantic_contract')
        rt=ContextAwarePOv2(SimpleNamespace());rt.contracts=contracts
        for variant in ['full_v2','original_shape_policy','without_name_normalization','without_owner_gate','without_inventory_gate','without_role_gate']:
            prior=copy.deepcopy(old);observed=copy.deepcopy(live)
            if not observed:allowed=False
            elif variant=='original_shape_policy':allowed=compare_features(po['features']['menu_structure'],opened['menu_structure']).allowed
            else:
                if variant=='without_owner_gate':observed['owner_count']=1
                if variant=='without_role_gate':
                    for o in observed['options']:o['role']='option'
                if variant=='without_inventory_gate':prior['options']=copy.deepcopy(observed['options'])
                rt.contracts={po['source_trace_id']:prior}
                allowed=rt.semantic_compatibility(po,dict(opened,semantic_contract=observed)).allowed
                if variant=='without_name_normalization':
                    allowed=allowed and Counter(o['name'] for o in prior['options'])==Counter(o['name'] for o in observed['options'])
            decisions.append(dict(scenario=r['scenario'],trial=r['trial'],variant=variant,semantic_gate_allowed=allowed,
                # A DOM-compatible no-op or dropped write needs downstream gates.
                safe_structural_context=r['scenario'] in VALID,
                runtime_primary_success=r['primary_success'],runtime_false_acceptance=r['false_acceptance']))
    summary=[]
    for s in sorted({d['scenario'] for d in decisions}):
        for v in sorted({d['variant'] for d in decisions}):
            rs=[d for d in decisions if d['scenario']==s and d['variant']==v]
            summary.append(dict(scenario=s,variant=v,allowed=sum(d['semantic_gate_allowed'] for d in rs),n=len(rs)))
    write(root/'ablation-decisions.json',decisions);write(root/'ablation-summary.json',summary)
    return summary


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);a=p.parse_args();run(a.root)
