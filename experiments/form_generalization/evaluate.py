"""Independent restored-fixture source/replay pairs using production exploration.

Only experiment entry routes, desired data and API/SQL oracles are app specific.
This runner never calls browser APIs or supplies workflow action scripts.
"""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import time
from experiments.po_reuse.evaluate import write


def run(command, log):
    started=time.monotonic()
    try:
        with log.open('w') as stream:
            result=subprocess.run([sys.executable,'-m',*command],stdout=stream,stderr=subprocess.STDOUT,timeout=270)
        return dict(exit_code=result.returncode,seconds=time.monotonic()-started)
    except subprocess.TimeoutExpired:
        return dict(exit_code=None,error='timeout',seconds=time.monotonic()-started)


def evaluate(root, first, pairs):
    seed=json.loads((root/'seed.json').read_text())
    trials=[]
    for number in range(first,first+pairs):
        phase=f'source-{number}'
        if (root/phase).exists():raise ValueError('Refusing to overwrite a source trial')
        source=run(['experiments.application_exploration.run','--output',str(root),'--phase',phase,
                    '--path','/boards/'+seed['boards'][0],'--role','manager','--minutes','2','--steps','15','--po'],root/f'{phase}.log')
        learning=root/phase/'learning.json'
        source['learning']=json.loads(learning.read_text()) if learning.exists() else {'status':'missing'}
        for workflow in ('project','board'):
            replay=f'{workflow}-replay-{number}'
            trial=dict(number=number,workflow=workflow,source=phase,source_result=source,replay=replay)
            if source['exit_code']==0 and source['learning'].get('status')=='complete':
                trial['replay_result']=run(['experiments.trace_to_po.run_replay',str(root),'--source',phase,
                      '--compiled',phase+'/po','--phase',replay,'--workflow',workflow],root/f'{replay}.log')
                for filename in ('task','independent-verification'):
                    path=root/replay/(filename+'.json')
                    if path.exists():trial[filename]=json.loads(path.read_text())
            else:trial['replay_result']={'error':'source-failed'}
            trials.append(trial)
            write(root/f'pairs-{first}-{pairs}.json',trials)
            print(json.dumps(dict(number=number,workflow=workflow,verified=trial.get('independent-verification',{}).get('verified',False))),flush=True)
    return trials


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('root',type=Path)
    parser.add_argument('--first',type=int,default=1)
    parser.add_argument('--pairs',type=int,default=5)
    args=parser.parse_args()
    evaluate(args.root.resolve(),args.first,args.pairs)
