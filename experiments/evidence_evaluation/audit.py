"""Automated evidence consistency checks, not independent correctness annotation."""
import argparse
import hashlib
import zipfile
from pathlib import Path
from core.page_objects import POGenerator, TraceAnalyzer, validate_po
from experiments.evidence_evaluation.campaign import read, write
from experiments.inline_forms.audit import native


def sources_for_capture(root):return [p for p in sorted(root.glob('source-*')) if (p/'phase.json').exists()]


def main():
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);a=p.parse_args();root=a.root.resolve();results=[]
    for source in sorted(root.glob('source-*')):
        if not (source/'phase.json').exists():continue
        for entry in read(source/'po/repository.json',{}).values():
            po=entry['definition'];trace=read(source/'po/traces'/(po['source_trace_id']+'.json'))
            result=dict(source=source.name,po_id=po['id'],kind='generated-definition')
            try:
                validate_po(po)
                assert TraceAnalyzer.qualifies(trace)
                assert POGenerator.generate(trace)==po
                for step in po['steps']:
                    if step['action']=='fill':assert step['value']=='{{'+step['parameter']+'}}'
                # Source scalar values must be abstracted from generated contract.
                for action in trace['actions']:
                    if action['action']=='fill' and action.get('input_value'):assert action['input_value'] not in str(po)
                matches=trace['independent_evidence']['matches'];assert len(matches)==1
                row=matches[0]['sql_row'];identifier=str(row['id'])
                final=read(source/'final-full-state.json');initial=read(source/'initial-full-state.json')
                assert any(row in rows for rows in final.values())
                assert all(identifier not in {str(r.get('id')) for r in rows} for rows in initial.values())
                assert matches[0]['api_readbacks']
                result['native']=native(source,trace)
                result['passed']=True
            except Exception as exc:result.update(passed=False,error=type(exc).__name__+': '+str(exc))
            results.append(result)
    rows=read(root/'campaign.json')['rows']+read(root/'dialog-followup.json',{}).get('rows',[])
    for row in rows:
        if row.get('status')!='executed':continue
        directory=root/row['name'];result=dict(name=row['name'],kind='warm-replay',verified_reuse=row['verified_reuse'])
        try:
            if row['verified_reuse']:
                po=read(directory/'repository-after.json')[row['po_id']]['definition']
                source=root/row['source'];original=read(source/'po/traces'/(po['source_trace_id']+'.json'))
                trace=read(directory/'po/traces'/(row['trace_id']+'.json'))
                assert TraceAnalyzer.qualifies(trace)
                source_row=original['independent_evidence']['matches'][0]['sql_row'];new=row['sql_rows'][0]
                assert str(source_row['id'])!=str(new['id']) and source_row['name']!=new['name']
                api=read(directory/'evaluator-api.json');assert api['error'] is None
                assert len(api['rows'])==1 and str(api['rows'][0]['id'])==str(new['id'])
                if row['workflow']=='list':
                    assert str(api['rows'][0]['boardId'])==str(new['board_id'])
                    assert str(source_row['board_id'])!=str(new['board_id'])
                    assert trace['context_binding']['status']=='verified'
                    result['native']=native(directory,trace)
                else:
                    if row['workflow']=='board':assert str(api['rows'][0]['projectId'])==str(new['project_id'])
                    result['native']=native(directory,trace)
            elif row.get('fault_exercised'):
                api=read(directory/'evaluator-api.json')
                assert api['error'] is None and not api['rows'] and not row['sql_rows']
                assert row['fault']['blocked']==1 and row['fallback_count']==0
                assert not row['false_acceptance'] and row.get('safe_abstention')
            result['passed']=True
        except Exception as exc:result.update(passed=False,error=type(exc).__name__+': '+str(exc))
        results.append(result)
    for directory in [*sources_for_capture(root),*[root/r['name'] for r in rows if r.get('status')=='executed']]:
        archives=list(directory.glob('browser-trace*.zip'));result=dict(name=directory.name,kind='native-capture')
        try:
            assert archives
            for archive in archives:
                with zipfile.ZipFile(archive) as z:
                    assert z.testzip() is None and any(n.endswith('.trace') for n in z.namelist())
            result['passed']=True
        except Exception as exc:result.update(passed=False,error=type(exc).__name__+': '+str(exc))
        results.append(result)
    manifest={str(p.relative_to(root)):hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob('*') if p.is_file() and p.name not in {'file-manifest.json','automated-audit.json'}}
    write(root/'automated-audit.json',dict(independent_human_review=False,checks=results,passed=sum(r['passed'] for r in results),total=len(results)))
    write(root/'file-manifest.json',manifest)
    print(sum(r['passed'] for r in results),'/',len(results))

if __name__=='__main__':main()
