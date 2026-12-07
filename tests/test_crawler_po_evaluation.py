import json
from experiments.crawler_po.run import configuration
from experiments.crawler_po.acceptance import assess


def test_no_function_specific_hints_or_oracles_in_crawler_configuration(tmp_path):
    for enriched in (False,True):
        config=configuration(tmp_path,'http://crawler.test',network=enriched)
        assert config['AUT_ROOT_URL']=='http://crawler.test/'
        for key in ('FORM_TASK_FILE','DROPDOWN_TASK_FILE','PO_PERSISTENCE_ADAPTER','ISTANBUL_COVERAGE_URL'):
            assert config[key]==''
        for key in ('ENABLE_KNOWLEDGE_PERSISTENCE','ENABLE_SEED_URLS','ENABLE_VAULT_CREDENTIALS','ENABLE_AUTH_BOOTSTRAP'):
            assert config[key]=='0'
        assert config['PO_AUTO_WORKFLOW_ENABLED']==str(int(enriched))
        assert 'readback_kind' not in json.dumps(config)


def test_generated_json_and_legacy_reuse_do_not_pass_workflow_utility_gate(tmp_path):
    (tmp_path/'po').mkdir()
    (tmp_path/'result.json').write_text(json.dumps(dict(exit_code=0,timed_out=False,no_prescribed_workflows=True,
        profile='dom-only',worker=dict(error_type=None,counters={'observations':10}))))
    entries={'candidate':{'definition':{'component_type':'workflow','lifecycle':{'status':'validated'}},'successes':0},
             'legacy':{'definition':{'component_type':'type-and-commit'},'successes':100}}
    path=tmp_path/'po/repository.json';path.write_text(json.dumps(entries))
    result=assess(tmp_path)
    assert not result['passed'] and result['successful_workflow_reuses']==0
    assert 'no-natural-successful-workflow-reuse' in result['reasons']
    entries['candidate']['definition']['lifecycle']['status']='replay-verified'
    entries['candidate']['successes']=1;path.write_text(json.dumps(entries))
    assert not assess(tmp_path)['passed'] # a repository counter is insufficient evidence


def test_scripted_run_is_never_accepted_as_crawler_evidence(tmp_path):
    (tmp_path/'po').mkdir()
    (tmp_path/'result.json').write_text(json.dumps(dict(exit_code=0,no_prescribed_workflows=False,
        worker={'counters':{'observations':10}})))
    (tmp_path/'po/repository.json').write_text(json.dumps({'po':{
        'definition':{'component_type':'workflow','lifecycle':{'status':'replay-verified'}},'successes':10}}))
    assert 'prescribed-workflows-not-eligible' in assess(tmp_path)['reasons']


def evidence_run(tmp_path, collections):
    po = tmp_path/'po'; (po/'automatic').mkdir(parents=True); (po/'traces').mkdir()
    (tmp_path/'result.json').write_text(json.dumps(dict(exit_code=0, no_prescribed_workflows=True,
        worker={'counters': {'observations': 10, 'workflow_generation_requests': len(collections)}})))
    entries = {}
    for i, collection in enumerate(collections):
        po_id = 'learned'+str(i)
        source, validation, reuse = [po_id+'-'+kind for kind in ('source', 'validation', 'reuse')]
        entries[po_id] = {
            'definition': {'id': po_id, 'name': 'same model label', 'component_type': 'workflow',
                'source_trace_id': source, 'lifecycle': {'status': 'replay-verified'}},
            'automatic_contract': {'version': 'observed-create/1', 'collection': collection},
            'successes': 1,
            'validation_history': [{'kind': 'validation', 'success': True, 'context': 'ctx',
                'source_trace_id': validation, 'time': 1}],
            'reuse_history': [{'success': True, 'context': 'ctx', 'time': 2, 'source_trace_id': source,
                'evidence': {'source_trace_id': reuse}}]}
        for trace_id in (source, validation, reuse):
            selected = {'selection': 'planner-visible-learned-workflow', 'po_id': po_id,
                'completed': True, 'receipt': {'fresh_read': True, 'acknowledged_id_matches': True}}
            if trace_id == source:
                selected.update(status='generated', generated_ids=[po_id])
            (po/'automatic'/ (trace_id+'.json')).write_text(json.dumps(selected))
            trace = {'actions': [{'id': 'a0', 'execution_success': True}],
                'evidence': [{'kind': 'business', 'phase': 'after', 'value': True,
                    'covers': ['a0'], 'action_ref': 'a0'}]}
            (po/'traces'/ (trace_id+'.json')).write_text(json.dumps(trace))
    (po/'repository.json').write_text(json.dumps(entries))
    return po


def test_acceptance_requires_two_distinct_functions(tmp_path):
    evidence_run(tmp_path, ['widgets', 'widgets'])
    result = assess(tmp_path)
    assert not result['passed']
    assert result['independently_reused_functions'] == 1
    assert result['corroborated_natural_reuses'] == 2


def test_acceptance_correlates_each_function(tmp_path):
    po = evidence_run(tmp_path, ['widgets', 'notes'])
    assert assess(tmp_path)['passed']
    path = po/'automatic/learned1-reuse.json'
    selected = json.loads(path.read_text()); selected['selection'] = 'scripted-replay'
    path.write_text(json.dumps(selected))
    assert not assess(tmp_path)['passed']
    assert assess(tmp_path)['independently_reused_functions'] == 1


def test_reuse_before_qualification_and_missing_source_fail(tmp_path):
    po = evidence_run(tmp_path, ['widgets', 'notes'])
    path = po/'repository.json'; entries = json.loads(path.read_text())
    entries['learned1']['validation_history'][0]['time'] = 3
    path.write_text(json.dumps(entries))
    assert not assess(tmp_path)['passed']
    (po/'automatic/learned0-source.json').unlink()
    assert assess(tmp_path)['corroborated_natural_reuses'] == 0


def test_reuse_must_reference_retained_generated_source(tmp_path):
    po = evidence_run(tmp_path, ['widgets', 'notes'])
    path = po/'repository.json'; entries = json.loads(path.read_text())
    entries['learned1']['reuse_history'][0]['source_trace_id'] = 'unrelated'
    path.write_text(json.dumps(entries))
    assert not assess(tmp_path)['passed']


def test_binding_change_preserves_only_historical_reuse(tmp_path):
    po = evidence_run(tmp_path, ['widgets', 'notes'])
    path = po/'repository.json'; entries = json.loads(path.read_text())
    entry = entries['learned0']
    entry['generation_history'] = [entry['definition']['source_trace_id']]
    entry['definition']['source_trace_id'] = 'new-unverified-binding'
    entry['definition']['lifecycle']['status'] = 'validated'
    path.write_text(json.dumps(entries))
    assert assess(tmp_path)['passed']
    assert assess(tmp_path)['verified_workflows'] == 1


def test_llm_assistance_enables_real_planning_fill_and_rescue_gates(tmp_path):
    off=configuration(tmp_path,'http://crawler.test',network=True)
    on=configuration(tmp_path,'http://crawler.test',network=True,llm_assistance=True)
    changed={k for k in on if on[k]!=off[k]}
    assert changed == {'LLM_PLANNING','LLM_FILL','LLM_DIAGNOSTIC','ENABLE_LLM_DIAGNOSTIC',
                       'ENABLE_SUPERVISOR_LLM_ESCALATION','ENABLE_LLM_EXPLORATION_RESCUE'}
    assert all(on[k]=='1' and off[k]=='0' for k in changed)
    assert on['FORM_TASK_FILE']==on['DROPDOWN_TASK_FILE']==''
