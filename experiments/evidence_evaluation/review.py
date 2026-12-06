"""Export complete action streams and prediction-blind candidate packets.

Unsegmented actions remain reviewable for independent recall annotation. This
creates annotation templates, never ground-truth labels.
"""
import argparse
import hashlib
import json
from pathlib import Path
from experiments.po_reuse.evaluate import write


def main():
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);a=p.parse_args();root=a.root.resolve()
    out=root/'review';out.mkdir(exist_ok=False)
    keys=[];items=[]
    for source in sorted(root.glob('source-*')):
        if not (source/'phase.json').exists():continue
        events=[json.loads(line) for line in (source/'events.jsonl').read_text().splitlines()]
        # Full action inventory includes failures and submissions not segmented by
        # the analyzer. Reviewers mark their own windows, not only predictions.
        actions=[dict(event_index=i,**e) for i,e in enumerate(events) if e['kind']=='assessment_browser_action']
        identity=hashlib.sha256(source.name.encode()).hexdigest()[:12]
        write(out/(identity+'-actions.json'),actions)
        write(out/(identity+'-evidence.json'),dict(initial=str(source/'initial-full-state.json'),final=str(source/'final-full-state.json'),
            snapshots=str(source/'snapshots.jsonl'),api=str(source/'application-readbacks.json'),native=[str(p) for p in source.glob('browser-trace*.zip')]))
        for path in sorted((source/'po/traces').glob('*.json')):
            trace=json.loads(path.read_text());key=hashlib.sha256((source.name+path.name).encode()).hexdigest()[:12]
            blinded={k:v for k,v in trace.items() if k not in {'accepted','rejection_reason'}}
            write(out/(key+'-trace.json'),blinded)
            items.append(dict(item_id=key,stream_id=identity,kind='trace',reviewer_id=None,qualifies=None,reason=None,start_event=None,end_event=None))
            keys.append(dict(item_id=key,source=str(path),predicted_accepted=trace.get('accepted')))
        entries=json.loads((source/'po/repository.json').read_text()) if (source/'po/repository.json').exists() else {}
        for entry in entries.values():
            definition=entry['definition'];key=hashlib.sha256((source.name+definition['id']).encode()).hexdigest()[:12]
            write(out/(key+'-definition.json'),definition)
            items.append(dict(item_id=key,stream_id=identity,kind='definition',reviewer_id=None,correct=None,parameter_abstraction_correct=None,reason=None))
            keys.append(dict(item_id=key,source=source.name,po_id=definition['id']))
    for reviewer in (1,2):write(out/f'reviewer-{reviewer}.json',dict(status='unreviewed',independent_reviewer=None,items=items,missed_windows=[]))
    write(out/'prediction-key.DO-NOT-GIVE-REVIEWERS.json',keys)
    (out/'README.md').write_text('''# Independent annotation packet

Give each independent reviewer a separate template and evidence access, excluding
prediction-key.DO-NOT-GIVE-REVIEWERS.json and campaign results. Reviewers should
not inspect repository analysis.json or accepted/rejected flags. Blinding is
partial: definitions are recognizably generated and source paths can reveal arm.
Review all complete action streams, including unsegmented windows, to mark missed
eligible operations. Use ordered opener/owned fields/submit, complete intended
inputs, compatible context, lifecycle evidence, and corroborated persistence as
the qualification rubric. UI reset or browser return alone is insufficient.

For definitions check trace-supported steps, complete control inventory,
placeholder abstraction with no source literals, context constraints, lifecycle,
and generated-to-source lineage. Enter null when evidence cannot decide. Record
reviewer identity and conflicts of interest. Freeze separate reviews before
adjudication; report raw agreement and Cohen kappa, then adjudicated precision,
recall, PO accuracy and parameter accuracy with explicit denominators and CIs.
Annotate missed windows in missed_windows using stream_id and event indexes.
Current templates are UNREVIEWED and are not a ground-truth dataset.
''')

if __name__=='__main__':main()
