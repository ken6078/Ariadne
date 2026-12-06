"""Prospective deterministic contract assignment after ambiguous pilot assignments.

Original ambiguity rows remain in campaign.json. This is a separate diagnostic
cohort, not replacement data or a repair of generated definitions.
"""
import argparse
import random
from pathlib import Path
from experiments.evidence_evaluation.campaign import read, replay, Environment, write, hashes


def main():
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);a=p.parse_args();root=a.root.resolve()
    if (root/'dialog-followup.json').exists():raise ValueError('Refusing overwrite')
    fixture=read(root/'fixture.json');env=Environment(fixture['docker'],fixture['port'],fixture['prefix'])
    assignments=[]
    for source in sorted(root.glob('source-*')):
        if not (source/'phase.json').exists():continue
        from experiments.evidence_evaluation.campaign import definitions
        for workflow in ('project','board'):
            candidates=definitions(source,workflow)
            def order(definition):
                trace=read(source/'po/traces'/(definition['source_trace_id']+'.json'))
                return trace['actions'][0]['source_reference']['event_index'],definition['id']
            selected=min(candidates,key=order)['id'] if candidates else None
            for mode in ('full','strict'):assignments.append(dict(source=source.name,workflow=workflow,mode=mode,selected_id=selected))
    random.Random(20261207).shuffle(assignments)
    manifest=dict(pilot=True,rule='earliest source browser event, then id tie-break',order=assignments,rows=[],source_hashes=hashes())
    write(root/'dialog-followup.json',manifest)
    for assignment in assignments:
        source=root/assignment['source'];name=f"followup-{source.name}-{assignment['workflow']}-{assignment['mode']}"
        row=replay(root,env,source,assignment['workflow'],name,assignment['mode'],20261207,assignment['selected_id'])
        manifest['rows'].append(row);write(root/'dialog-followup.json',manifest)
        print(name,row.get('verified_reuse'),flush=True)
    manifest['production_sources_unchanged']=manifest['source_hashes']==hashes();manifest['status']='complete'
    write(root/'dialog-followup.json',manifest)

if __name__=='__main__':main()
