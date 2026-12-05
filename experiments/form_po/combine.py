"""Combine disjoint condition shards only when frozen evidence agrees."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil
from experiments.po_reuse.evaluate import write


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path,required=True);p.add_argument('shards',nargs='+',type=Path);a=p.parse_args()
    if a.output.exists() and any(a.output.iterdir()):p.error('Output must be empty')
    manifests=[json.loads((s/'manifest.json').read_text()) for s in a.shards];base=manifests[0]
    seen=set();rows=[];initial_hashes=set()
    for shard,m in zip(a.shards,manifests):
        if m['status']!='completed' or m['pilot']:raise ValueError('Incomplete or pilot shard')
        for key in ['source_hashes','snapshot_sha256','image','groups','unchanged_dropdown_sources']:
            if m[key]!=base[key]:raise ValueError('Shard disagreement: '+key)
        if seen & set(m['scenarios']):raise ValueError('Overlapping condition shards')
        seen.update(m['scenarios'])
        for r in json.loads((shard/'runs.json').read_text()):
            initial=json.loads((shard/r['directory']/'initial-state.json').read_text())
            initial_hashes.add(hashlib.sha256(json.dumps(initial,sort_keys=True).encode()).hexdigest());rows.append(r)
    if len(initial_hashes)!=1:raise ValueError('Initial application state differs')
    a.output.mkdir(parents=True,exist_ok=True)
    for shard,m in zip(a.shards,manifests):
        for scenario in m['scenarios']:shutil.copytree(shard/scenario,a.output/scenario)
    for name in ['seed.json','initial-database.sql.gz']:shutil.copy2(a.shards[0]/name,a.output/name)
    merged=dict(base,scenarios=sorted(seen),shards=[dict(path=str(s),manifest=m) for s,m in zip(a.shards,manifests)],order=[o for m in manifests for o in m['order']],
                initial_state_sha256=next(iter(initial_hashes)),finished_utc=max(m['finished_utc'] for m in manifests))
    write(a.output/'manifest.json',merged);write(a.output/'runs.json',rows)
    print(f'Combined {len(rows)} runs across {len(seen)} conditions')
if __name__=='__main__':main()
