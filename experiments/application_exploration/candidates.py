"""Evidence-based candidate catalogue; creates no PO definitions or runtimes."""
import argparse
import json
import zipfile
from pathlib import Path
from experiments.application_exploration.analyze import lines,load,dump

def main():
 p=argparse.ArgumentParser();p.add_argument('root',type=Path);a=p.parse_args();root=a.root
 workflows=load(root/'workflow-evidence.json');candidates=[]
 def workflow_page(w):
  ss={s['id']:s for s in lines(root/w['phase']/'snapshots.jsonl')}
  for action in reversed(w['browser_actions']):
   if action.get('before') in ss:return ss[action['before']]['url']
  return 'See phase snapshots'
 def add(name,kind,priority,occurrences,sequence,reuse,pre,post,limits):
  candidates.append(dict(name=name,component_type=kind,priority=priority,observed_occurrences=occurrences,observed_sequence=sequence,reuse_opportunities=reuse,preconditions=pre,expected_postconditions=post,limitations=limits))
 creation=[dict(workflow=w['id'],phase=w['phase'],source_route=workflow_page(w),trace='events.jsonl + native browser trace',completed=w['completed']) for w in workflows if w['operation']=='post' and w['entity'] in ('projects','boards','lists','cards') and w['mutation_attempts']]
 add('Open / name / submit entity creation','Popup or inline create form','High',creation,'Open Add Project/Add Board/Add list/Add Card → observe name input or textarea → fill an actual generated name → click the observed submit control → inspect acknowledgement and new entity/view.','Project dashboard/sidebar creation, project board creation, board list/card creation. The observed names vary. Structural and ownership compatibility between these forms is unproven.','Authenticated fixture; creation permission; visible trigger; unique active name control; disposable parent entity.','Popup/inline editor closes or created entity appears; new ID exists in the correct parent in independently read server/SQL state.','Each occurrence links its actual final SQL completion status; creation can remain uncredited when later edits invalidate the final-name criterion. Reusing across distinct owner/form contracts requires further traces; do not infer one generic implementation from similar button labels.')
 profile=[dict(workflow=w['id'],phase=w['phase'],source_route='/settings/profile',completed=w['completed']) for w in workflows if w['operation']=='patch' and w['entity']=='users']
 add('Edit owned user-information form and commit','Multi-input form','High',profile,'Observe name/phone/organization form → fill actual values → click Save → observe updated form → read final user row. Multiple normal/long organization submissions are recorded.','Repeated profile editing across fresh route-entry runs; source UserInformationEditStep/UserInformationEdit offers a possible admin-user editor counterpart, whose completed trace is not yet established.','Authenticated editable user-information form; known owner; uniquely labelled fields; allowed values.','Submitted scalar values equal the persisted user fields; no validation error. Save alone or an optimistic display does not suffice.','Profile and /settings redirect are the same form, not proof of cross-page generalization. Repeated executions of this same form do not validate reuse in a different admin-user editor.')
 filters=[];popups=[]
 for d in sorted(root.iterdir()):
  if not (d/'phase.json').exists():continue
  evs=lines(d/'events.jsonl');ss={s['id']:s for s in lines(d/'snapshots.jsonl')}
  actions=[e for e in evs if e['kind']=='assessment_browser_action']
  fills=[e for e in actions if e['api'].endswith('fill') and (e.get('element') or {}).get('name')=='Filter projects...' and e['success']]
  for fill in fills:
   toggle=next((e for e in actions if e['seconds']>fill['seconds'] and 'Toggle filter: boards/projects' in (e.get('element') or {}).get('name','') and e['success']),None)
   if toggle:filters.append(dict(phase=d.name,source_route=ss[fill['before']]['url'],input_before=fill['before'],input_after=fill['after'],toggle_before=toggle['before'],toggle_after=toggle['after']))
  clicks=[e for e in actions if e['api'].endswith('click') and (e.get('element') or {}).get('name')=='Notifications' and e['success']]
  escapes=[]
  for trace in d.glob('browser-trace-*.zip'):
   with zipfile.ZipFile(trace) as archive:
    for member in archive.namelist():
     if member.endswith('.trace'):
      for raw in archive.read(member).splitlines():
       record=json.loads(raw)
       if record.get('type')=='before' and record.get('method')=='keyboardPress' and record.get('params',{}).get('key')=='Escape':escapes.append(dict(trace=trace.name,call_id=record.get('callId')))
  for first,second in zip(clicks,clicks[1:]):
   opened=ss[first['after']];closed=ss[second['before']]
   if escapes and opened['url']==closed['url'] and 'No unread notifications' in opened['text'] and 'No unread notifications' not in closed['text']:
    popups.append(dict(phase=d.name,source_route=opened['url'],first_before=first['before'],first_after=first['after'],dismissed_snapshot=second['before'],native_escape_calls=escapes));break
 add('Sidebar search with search-mode transition','Stateful search/filter','Medium',filters,'Fill the observed project filter with a generated query → click the observed boards/projects mode control → observe the sidebar search mode/results.','Same sidebar on board and card routes; possible project/sidebar reuse wherever this component is actually rendered. Query and selected mode are parameters.','Sidebar visible; unique filter input and mode trigger; known initial mode; stable seeded project/board names.','Input equals the requested query; mode indicator/placeholder changes as observed; result count/items correspond to that query and mode.','Only actual fill/mode sequences are candidates. Correct semantic result filtering and return-to-default behavior need a separate explicit oracle; a filled field is only a partial validation.')
 add('Open and dismiss shared notification popup','Popup lifecycle','Low',popups,'Click Notifications → observe popup content → production overlay handling dismisses it; Escape is retained in the native trace → a later snapshot on the same route shows the popup absent.','Shared header across settings, board, card and dashboard routes.','Authenticated header; no conflicting overlay; trigger visible.','Expected popup appears then disappears; underlying route remains stable.','No dynamic input or notification items in the seed. This is lifecycle reuse, not notification read/unread workflow validation. The native Escape call IDs and opened/closed snapshot IDs are retained. No second-trigger-click dismissal is inferred; the production overlay handler owns dismissal.')
 dump(root/'po-candidates.json',candidates)
 text=['# PO candidates','','These are research candidates derived from real browser traces. No candidate is a new PO type or a generated definition. Preconditions/postconditions below are proposed acceptance contracts grounded in observed behavior; they are not claims that every assertion has already been validated. Occurrences count recorded sequences, not successful PO replays.','']
 for c in candidates:
  text+=['## '+c['name'],'',f'- Component type / priority: {c["component_type"]}; {c["priority"]}.',f'- Observed trace occurrences: {len(c["observed_occurrences"])}.',f'- Observed interaction sequence: {c["observed_sequence"]}',f'- Reuse opportunities: {c["reuse_opportunities"]}',f'- Preconditions: {c["preconditions"]}',f'- Expected postconditions: {c["expected_postconditions"]}',f'- Validation limits: {c["limitations"]}','', '| Source page / phase | Evidence |','|---|---|']
  for o in c['observed_occurrences']:
   text.append('| '+str(o.get('source_route','')).replace('|','\\|')+' / '+o['phase']+' | `raw/'+o['phase']+'/snapshots.jsonl`; '+str({k:v for k,v in o.items() if k not in ('source_route','phase')}).replace('|','\\|')+' |')
  text.append('')
 text+=['## Await actual traces before proposing additional types','','Due-date selection, timer editing, markdown edit/preview/save, task/checklist editing, attachment upload, member/label selectors, membership permissions, destructive confirmations and credential editors are source-backed or visibly discovered opportunities. Their full interaction sequence and postconditions are not established by this bounded sweep. They remain a capture queue, not validated PO candidates. Existing Dropdown support remains unchanged. No absence of generated POs may be interpreted as evidence that these patterns cannot generalize.']
 (root.parent/'PO_CANDIDATES.md').write_text('\n'.join(text)+'\n')
 metrics=load(root/'metrics.json');metrics['po_reuse_opportunities']=dict(candidate_families=len(candidates),observed_occurrences=sum(len(c['observed_occurrences']) for c in candidates),repeated_occurrences_beyond_first=sum(max(0,len(c['observed_occurrences'])-1) for c in candidates),scope='Potential repeated trace occurrences; compatibility and actual reuse unvalidated')
 dump(root/'metrics.json',metrics)
if __name__=='__main__':main()
