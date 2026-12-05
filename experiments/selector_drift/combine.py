"""Merge disjoint condition shards after verifying shared source and SQL identity."""
import argparse
import shutil
from pathlib import Path
from experiments.selector_drift.analyze import read, audit
from experiments.po_reuse.evaluate import write


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--output',required=True,type=Path)
    p.add_argument('shards',nargs='+',type=Path)
    a=p.parse_args()
    manifests=[read(s/'manifest.json') for s in a.shards]
    reference=manifests[0]
    assert all(m['status']=='collected' and m['source_unchanged'] and not m['pilot'] for m in manifests)
    for key in ['snapshot_sha256','source_hashes','groups','seed','trials','image']:
        assert all(m[key]==reference[key] for m in manifests),key
    scenarios=[s for m in manifests for s in m['scenarios']]
    assert len(scenarios)==len(set(scenarios)), 'Overlapping conditions'
    out=a.output
    assert not out.exists() or not any(out.iterdir())
    out.mkdir(parents=True,exist_ok=True)
    rows=[]
    (out/'shard-metadata').mkdir()
    for source,m in zip(a.shards,manifests):
        audit(source)
        metadata=out/'shard-metadata'/source.name
        metadata.mkdir()
        for filename in ['manifest.json','goals.json']:
            shutil.copyfile(source/filename,metadata/filename)
        for scenario in m['scenarios']:
            shutil.copytree(source/scenario,out/scenario)
        rows.extend(read(source/'runs.json'))
    for file in ['seed.json','initial-database.sql.gz']:
        shutil.copyfile(a.shards[0]/file,out/file)
    merged=dict(reference,scenarios=scenarios,order=[item for m in manifests for item in m['order']],
                shards=[str(s) for s in a.shards],started_utc=min(m['started_utc'] for m in manifests),
                finished_utc=max(m['finished_utc'] for m in manifests))
    write(out/'manifest.json',merged);write(out/'runs.json',rows)
    audit(out)


if __name__=='__main__':main()
