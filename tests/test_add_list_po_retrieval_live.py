"""Opt-in Cold generation / Warm production replay with independent API/SQL."""
import os
from pathlib import Path

import pytest

from experiments.abc_harness.protocol import task
from experiments.abc_harness.run import phase, dump, save_snapshot, read
from experiments.po_reuse.evaluate import Environment, request, write
from core.semantic_identity import form_candidate_identity


def test_add_list_cold_warm_canonical_retrieval():
    destination=os.environ.get('ABC_PO_LIVE_OUTPUT')
    if not destination:pytest.skip('Set ABC_PO_LIVE_OUTPUT to a new evidence directory')
    root=Path(destination).resolve();root.mkdir(parents=True,exist_ok=False)
    env=Environment('docker',3412,'abc-po-'+root.name.lower().replace('_','-'))
    try:
        env.setup();fixture=env.seed()
        cold=task('list',env.base,'/boards/'+str(fixture['boards'][0]),'Canonical retrieval cold','cold')
        warm=task('list',env.base,'/boards/'+str(fixture['boards'][1]),'Canonical retrieval warm','warm')
        snapshot=dump(env);save_snapshot(root/'cold-database.sql.gz',snapshot)
        c=phase(env,root/'cold','C','list',cold,snapshot,20261206)
        write(root/'cold-result.json',c)
        assert c['completed'] and c['learning']['generated_definitions'] > 0
        repository=read(root/'cold/po/repository.json')
        definitions=[e['definition'] for e in repository.values()]
        assert any(p['steps'][0]['label']=='Add List' for p in definitions)
        assert all(form_candidate_identity(p['steps'][0]['label'],p['steps'][-1]['label'])==('add list','add list') for p in definitions)
        learned=dump(env);save_snapshot(root/'warm-database.sql.gz',learned)
        w=phase(env,root/'warm','C','list',warm,learned,20261206,root/'cold')
        write(root/'warm-result.json',w)
        assert w['completed'] and w['reuse_success'] and w['po_replayed']
        assert w['po_outcome']['attempted'] and w['po_outcome']['replayed'] and not w['fallback']
        assert w['oracle']['completed'] and w['oracle']['api_sql_agree']
        assert len(w['oracle']['all_new_sql_rows'])==1 and not w['oracle']['duplicates']
        entries=read(root/'warm/po/repository.json')
        traces=[read(p) for p in (root/'warm/po/traces').glob('*.json')]
        assert any(t.get('context_binding',{}).get('status')=='verified' for t in traces)
        replay_traces=[t for t in traces if t.get('replay') and t.get('accepted')]
        assert len(replay_traces)==1 and len(replay_traces[0]['actions']) >= 3
        assert all(a['execution_success'] and a['validated'] for a in replay_traces[0]['actions'])
        from core.form_objects import compare_form
        from core.po_context import Compatibility
        live_contract=replay_traces[0]['actions'][0]['after']
        required=compare_form(definitions[0]['features'],live_contract).classification==Compatibility.ADAPTABLE
        assert w['po_outcome']['dynamic_rebound'] is required
        write(root/'dynamic-rebinding.json',dict(required=required,
              dynamic_rebound=w['po_outcome']['dynamic_rebound'],
              matching=w['po_outcome']['matching'],live_contract=live_contract))
        bindings=read(root/'warm/task.json')['semantic_bindings']
        assert any(b.get('source_reference',{}).get('source_trace_id') and
                   b.get('live_locator')==dict(role='button',name='Add list',exact=True)
                   for b in bindings)
        assert any(e['reuse_history'] and e['reuse_history'][-1]['success'] for e in entries.values())
        write(root/'result.json',dict(passed=True,cold=c,warm=w,raw_opener='Add List',canonical_identity='add list'))
    finally:env.close()
