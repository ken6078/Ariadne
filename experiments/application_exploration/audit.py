"""Evidence integrity audit; fails instead of silently accepting incomplete runs."""
import argparse
import hashlib
import json
from pathlib import Path
import zipfile

def main():
 p=argparse.ArgumentParser();p.add_argument('root',type=Path);a=p.parse_args();root=a.root
 fixture=json.loads((root/'fixture.json').read_text());checks={};artifacts={};not_applicable={}
 for path in root.glob('*/phase.json'):
  d=path.parent;phase=json.loads(path.read_text());events=[json.loads(x) for x in (d/'events.jsonl').read_text().splitlines()];snapshots=[json.loads(x) for x in (d/'snapshots.jsonl').read_text().splitlines()];ids={s['id'] for s in snapshots}
  checks[d.name+':exit_zero']=phase['exit_code']==0
  checks[d.name+':worker_finished']=any(e['kind']=='worker_end' and e['exit_code']==0 for e in events)
  checks[d.name+':snapshot_references']=all(e.get(k) is None or e[k] in ids for e in events for k in ('before','after','snapshot'))
  traces=list(d.glob('browser-trace-*.zip'));checks[d.name+':trace_present']=bool(traces)
  checks[d.name+':trace_integrity']=all(zipfile.ZipFile(z).testzip() is None for z in traces)
  checks[d.name+':browser_coverage']=(d/'browser-coverage.json.gz').exists()
  has_plans=any(e['kind'] in ('plan_snapshot','planner') for e in events)
  checks[d.name+':plantree']=bool(list(d.glob('agent/**/plantree/plan_tree.json'))) if has_plans else True
  if not has_plans:not_applicable[d.name+':plantree']='No plans emitted in this phase; no PlanTree artifact is expected'
  checks[d.name+':production_webgraph']=bool(list(d.glob('agent/**/webgraph/*')))
  checks[d.name+':no_snapshot_errors']=not any(e['kind']=='snapshot_error' for e in events)
  config=json.loads((d/'configuration.json').read_text());expected_active=any(config.get(f)=='1' for f in ('PO_TRACE_ENABLED','PO_GENERATION_ENABLED','PO_REUSE_ENABLED'))
  runtimes=[e for e in events if e['kind']=='runtime'];checks[d.name+':runtime_flag_boundary']=bool(runtimes) and all(e['active']==expected_active for e in runtimes)
  checks[d.name+':server_coverage']=(d/'server-coverage.json.gz').exists() and (d/'coverage-summary.json').exists()
 for name,expected in fixture['source_hashes'].items():checks['source:'+name]=hashlib.sha256(Path(name).read_bytes()).hexdigest()==expected
 if (root/'metrics.json').exists():
  metrics=json.loads((root/'metrics.json').read_text())
  checks['metrics:phase_count']=metrics['phases']==len(list(root.glob('*/phase.json')))
  checks['metrics:coverage_bounds']=all(0<=metrics[k]['numerator']<=metrics[k]['denominator'] for k in ('route_coverage','page_coverage','action_coverage','navigation_transition_coverage'))
  workflow=metrics.get('workflow_completion',{});checks['metrics:workflow_bounds']=0<=workflow.get('completed',0)<=workflow.get('attempts',0)
  checks['metrics:no_zero_denominator_replay_rate']=metrics['po_reuse_attempts']!=0 or metrics['po_reuse_success_rate'] is None
 for path in root.rglob('*'):
  if path.is_file() and 'pilots' not in path.parts and path.name!='evidence-audit.json':
   artifacts[str(path.relative_to(root))]=dict(bytes=path.stat().st_size,sha256=hashlib.sha256(path.read_bytes()).hexdigest())
 result=dict(passed=all(checks.values()),checks=checks,not_applicable=not_applicable,artifacts=artifacts)
 (root/'evidence-audit.json').write_text(json.dumps(result,indent=2)+'\n')
 print(json.dumps(dict(passed=result['passed'],failed=[k for k,v in checks.items() if not v],artifacts=len(artifacts)),indent=2))
 raise SystemExit(0 if result['passed'] else 1)
if __name__=='__main__':main()
