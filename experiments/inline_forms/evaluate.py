"""No browser action scripts: normal exploration followed by planned PO replay."""
import argparse
import json
from pathlib import Path
from experiments.form_generalization.evaluate import run
from experiments.po_reuse.evaluate import write


def evaluate(root,first,pairs):
    seed=json.loads((root/'seed.json').read_text())
    trials=[]
    for n in range(first,first+pairs):
        source=f'source-{n}';replay=f'list-replay-{n}'
        if (root/source).exists() or (root/replay).exists():raise ValueError('Refusing to overwrite evidence')
        trial=dict(number=n,source=source,replay=replay)
        trial['source_result']=run(['experiments.application_exploration.run','--output',str(root),'--phase',source,
            '--path','/','--role','admin','--minutes','3','--steps','80','--po'],root/(source+'.log'))
        learning=root/source/'learning.json'
        trial['learning']=json.loads(learning.read_text()) if learning.exists() else dict(status='missing')
        repo=root/source/'po/repository.json'
        definitions=json.loads(repo.read_text()) if repo.exists() else {}
        inline=[v['definition'] for v in definitions.values() if v['definition'].get('completion',{}).get('form_state')=='open-reset']
        trial['inline_candidates']=len(inline)
        if trial['source_result']['exit_code']==0 and len(inline)==1:
            target=seed['boards'][1]
            trial['replay_result']=run(['experiments.trace_to_po.run_replay',str(root),'--source',source,'--compiled',source+'/po',
                '--phase',replay,'--workflow','list','--target-board',target],root/(replay+'.log'))
            for file in ('task','independent-verification'):
                p=root/replay/(file+'.json')
                if p.exists():trial[file]=json.loads(p.read_text())
        else:trial['replay_result']=dict(error='no-unique-inline-candidate')
        trials.append(trial)
        write(root/f'inline-pairs-{first}-{pairs}.json',trials)
        print(json.dumps(dict(number=n,candidates=len(inline),verified=trial.get('independent-verification',{}).get('verified',False))),flush=True)
    return trials


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--first',type=int,default=1);p.add_argument('--pairs',type=int,default=5)
    a=p.parse_args();evaluate(a.root.resolve(),a.first,a.pairs)
