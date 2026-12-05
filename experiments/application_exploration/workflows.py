"""Extract observed mutation workflows with separate acknowledgement/SQL evidence."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re
from experiments.application_exploration.analyze import lines,load,cell,dump

TABLES={'projects':'project','boards':'board','lists':'list','cards':'card','tasks':'task','users':'user_account','user-prefs':'user_prefs','core-settings':'core','labels':'label','comment-actions':'action'}
def snake(k):return re.sub(r'[A-Z]',lambda m:'_'+m[0].lower(),k)
def main():
 p=argparse.ArgumentParser();p.add_argument('root',type=Path);a=p.parse_args();root=a.root
 mutations=load(root/'mutations.json');groups=defaultdict(list)
 for m in mutations:
  req=m['request'];path=req['route'].split('?')[0].split('/');entity=path[-1] if req['operation']=='post' else path[-2]
  if entity not in TABLES:continue
  item=m['response'].get('body',{}).get('item') or {};identity=item.get('id',path[-1])
  groups[m['phase'],entity,req['operation'],str(identity)].append(m)
 evidence=[]
 for (phase,entity,operation,identity),ms in sorted(groups.items()):
  first,last=ms[0],ms[-1];evs=lines(root/phase/'events.jsonl');ss=lines(root/phase/'snapshots.jsonl')
  request=last['request'];end=request['seconds'];start=first['request']['seconds']-15
  byid={s['id']:s for s in ss}
  offsets=[e['seconds']-byid[e['after']]['seconds'] for e in evs if e['kind']=='assessment_browser_action' and e.get('after') in byid]
  offset=min(offsets) if offsets else 0
  def action_started(e):return byid[e['before']]['seconds']+offset if e.get('before') in byid else e['seconds']
  actions=[dict(api=e['api'],element=e.get('element'),target=e.get('target'),args=e.get('args'),success=e['success'],before=e.get('before'),after=e.get('after'),seconds=e['seconds']) for e in evs if e['kind']=='assessment_browser_action' and start<=action_started(e)<=end+0.05]
  state_path=root/phase/'final-full-state.json';persisted=None;criterion=''
  if state_path.exists():
   rows=load(state_path).get(TABLES[entity],[])
   row=next((r for r in rows if str(r.get('id'))==identity),None)
   fields={k:v for k,v in request.get('data',{}).items() if row and snake(k) in row and k not in ('password','position')}
   persisted=bool(row and all(row[snake(k)]==v for k,v in fields.items()))
   criterion='Final independent SQL row exists and matches last submitted scalar fields: '+', '.join(fields)
  elif entity=='boards' and operation=='post':
   persisted=identity in load(root/phase/'final-state.json')['boards'];criterion='New board ID exists in final independent SQL board list; names not read by this early oracle'
  else:criterion='No independent full-table oracle captured in this early phase; acknowledgement alone is insufficient'
  result=dict(id='W'+str(len(evidence)+1).zfill(3),phase=phase,entity=entity,operation=operation,item_id=identity,mutation_attempts=len(ms),request=request,acknowledged=all(m['acknowledged'] for m in ms),browser_actions=actions,criterion=criterion,persisted=persisted,completed=bool(persisted and actions and all(m['acknowledged'] for m in ms)),scope='Observed mutation workflow; repeated submissions to the same entity are one attempt with last-value final-state criterion')
  evidence.append(result)
 # Include observed create/auth submissions that never reached a mutation.
 # Otherwise the completion denominator would select only server successes.
 labels={'add card':('cards','post'),'add list':('lists','post'),'add board':('boards','post'),'add project':('projects','post'),'add user':('users','post'),'register':('registration','post'),'sign up':('registration','post'),'create account':('registration','post'),'log in':('authentication','post'),'sign in':('authentication','post')}
 for d in sorted(root.iterdir()):
  if not (d/'phase.json').exists():continue
  grouped=defaultdict(list)
  for e in lines(d/'events.jsonl'):
   element=e.get('element') or {};label=element.get('name','').strip().lower()
   if e['kind']=='assessment_browser_action' and element.get('type')=='submit' and label in labels:grouped[labels[label]].append(e)
  for (entity,operation),acts in grouped.items():
   if any(w['phase']==d.name and w['entity']==entity and w['operation']==operation for w in evidence):continue
   evidence.append(dict(id='W'+str(len(evidence)+1).zfill(3),phase=d.name,entity=entity,operation=operation,item_id=None,mutation_attempts=0,request=None,acknowledged=False,browser_actions=acts,criterion='Observed submit interaction has no captured successful entity mutation or independent completion evidence',persisted=None,completed=False,scope='Incomplete or unvalidated submit workflow; included in conservative completion denominator'))
 dump(root/'workflow-evidence.json',evidence)
 output=['# Workflow inventory','','Only browser-observed interaction traces are listed. These are observed mutation and submit workflows, not a catalogue of imagined business scenarios. Repeated submissions to the same entity within a phase form one attempt, evaluated against the last submitted values at phase end. A server acknowledgement is reported separately from independent SQL persistence. Native traces retain JavaScript-based strategy actions that are absent from the public API excerpt below.','','| ID | Phase | Observed workflow | Captured sequence (last actions) | Postcondition / result |','|---|---|---|---|---|']
 for w in evidence:
  sequence=' → '.join(a['api'].split('.')[-1]+' '+str((a.get('element') or {}).get('name') or a.get('args') or '')[:65] for a in w['browser_actions'][-7:])
  result='Completed' if w['completed'] else 'Persistence unmeasured' if w['persisted'] is None else 'Not completed against final-state criterion'
  output.append(f'| {w["id"]} | {w["phase"]} | {w["operation"].upper()} {w["entity"]}; {w["mutation_attempts"]} submission(s) | {cell(sequence)} | {result}. {cell(w["criterion"])} |')
 output+=['','The full ordered excerpts, request values, acknowledgement status and SQL criteria are in `raw/workflow-evidence.json`. For each row inspect the same phase’s `events.jsonl`, `snapshots.jsonl`, native trace ZIP, and `final-full-state.json` (or the explicitly limited early `final-state.json`). Excerpts use a bounded preceding window; concurrent or unrelated controls can appear and are not automatically promoted into a PO trace.','','## Observed navigation and incomplete workflows','','Dashboard/project/board navigation, settings navigation, profile-menu exploration, board/project filter inputs, popup opening/closing and card detail viewing are captured in `raw/actions.json` and `raw/navigation.json`. Their UI postconditions are counted separately; opening a card or typing a filter is not a completed card-editing business workflow. Source-only capabilities are listed in the component inventory and remain unvalidated until an actual trace and outcome are captured.','','## Completion denominator','','Conservative completion rate is independently verified completed groups / all observed workflow groups, including submissions without a captured successful mutation. Attempts lacking an oracle remain unmeasured and receive no completion credit. This avoids selecting only successful mutations, but remains an observed-workflow rate rather than coverage of all possible workflows. Read-only navigation, UI input validation, and server-acknowledged operations are separate counts.']
 (root.parent/'WORKFLOW_INVENTORY.md').write_text('\n'.join(output)+'\n')
 metrics=load(root/'metrics.json');eligible=[w for w in evidence if w['persisted'] is not None];metrics['workflow_completion']=dict(completed=sum(w['completed'] for w in eligible),attempts=len(evidence),oracle_available=len(eligible),unmeasured=len(evidence)-len(eligible),rate=sum(w['completed'] for w in eligible)/len(evidence) if evidence else None,scope='Conservative verified completion / all observed mutation and submit workflow groups; unknown outcomes receive no credit; not all possible workflows')
 dump(root/'metrics.json',metrics)
 print(json.dumps(metrics['workflow_completion'],indent=2))
if __name__=='__main__':main()
