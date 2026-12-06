"""Frozen common task definitions, method configurations and independent oracle."""
from experiments.po_reuse.evaluate import request

METHODS={
 'A':dict(COMPONENT_MEMORY_ENABLED='0',PO_TRACE_ENABLED='0',PO_GENERATION_ENABLED='0',PO_REUSE_ENABLED='0'),
 'B':dict(COMPONENT_MEMORY_ENABLED='1',PO_TRACE_ENABLED='0',PO_GENERATION_ENABLED='0',PO_REUSE_ENABLED='0'),
 'C':dict(COMPONENT_MEMORY_ENABLED='0',PO_TRACE_ENABLED='1',PO_GENERATION_ENABLED='1',PO_REUSE_ENABLED='1'),
}
COMMON=dict(ENABLE_PLAYWRIGHT='1',PLAYWRIGHT_HEADLESS='1',SHOW_BROWSER='0',HEADED_MODE='0',PY_AGENT_HEADLESS='1',
 PLAYWRIGHT_TIMEOUT_MS='2500',PLAYWRIGHT_SLOW_MO='0',TIMEOUT_MIN='1',MAX_AGENT_STEPS='5',
 ENABLE_KNOWLEDGE_PERSISTENCE='0',ENABLE_SEED_URLS='0',ENABLE_AUTH_BOOTSTRAP='0',ENABLE_ROLE_CYCLE_EXPLORATION='0',
 LLM_CLASSIFY='0',LLM_FILL='0',LLM_PLANNING='0',ENABLE_LLM_DIAGNOSTIC='0',LLM_DIAGNOSTIC='0',ENABLE_LLM_ISP='0',
 ENABLE_SUPERVISOR_LLM_ESCALATION='0',ENABLE_LLM_EXPLORATION_RESCUE='0',LLM_PROVIDER='openai',
 ENABLE_STRUCTURED_OBSERVER='1',ENABLE_GRAPH_PLAN_CONTEXT='1',ENABLE_WORKFLOW_OPPORTUNITY_ACTIONS='1',
 ENABLE_BDD_WORKFLOW_PLANNER='1',ENABLE_WORKFLOW_COMMITMENT_POLICY='1',ENABLE_SELF_TEARDOWN='0',ENABLE_FORM_PO='0',
 PO_RUNTIME_POLICY='context',PO_PERSISTENCE_ADAPTER='4gaboards',PO_CAPTURE_SYNTHETIC_VALUES='1',
 RESULTS_RUN_BASENAME='experiment',RESULTS_DAY='abc',RESULTS_ALIAS_SCOPE='none',CAPTURE_STEP_SCREENSHOTS='0',ASSESSMENT_ROLE='admin')


def task(workflow,base,parent,value,phase):
    opener='Add list' if workflow=='list' else 'Add '+workflow.title()
    return dict(goal=f'{phase}: {opener}',start_url=base+parent,opener=opener,
                data={'Enter '+workflow+' name...':value},
                submit_label='Add list' if workflow=='list' else opener,readback_kind=workflow+'-creation',
                binding_context=dict(owner_href=parent+'/settings',owner_description='[Selected Project]') if workflow=='board' else None)


def evaluate(env,workflow,spec,initial,final,token):
    """Evaluator-owned API + PostgreSQL evidence. No runtime result/PO contract."""
    old={str(r['id']) for r in initial[workflow]}
    values=list(spec['data'].values())
    # Inspect every new matching row; duplicates must never become success.
    new_rows=[r for r in final[workflow] if str(r['id']) not in old]
    rows=[r for r in new_rows if r.get('name') in values]
    parent=spec['start_url'].rstrip('/').split('/')[-1]
    parent_key={'board':'project_id','list':'board_id'}.get(workflow)
    api=[];error=None
    try:
        if workflow=='list':
            body=request(env.base+'/api/boards/'+parent,token=token)
            api=[r for r in body.get('included',{}).get('lists',[]) if str(r['id']) not in old and r.get('name') in values]
        elif workflow=='project':
            api=[r for r in request(env.base+'/api/projects',token=token).get('items',[]) if str(r['id']) not in old and r.get('name') in values]
        else:
            api=[r for r in request(env.base+'/api/projects/'+parent,token=token).get('included',{}).get('boards',[]) if str(r['id']) not in old and r.get('name') in values]
    except Exception as exc:error=type(exc).__name__+': '+str(exc)
    success=bool(error is None and len(new_rows)==len(rows)==len(api)==1 and str(rows[0]['id'])==str(api[0]['id'])
                 and rows[0]['name']==api[0]['name']==values[0]
                 and (parent_key is None or str(rows[0].get(parent_key))==parent==str(api[0].get({'board':'projectId','list':'boardId'}[workflow]))))
    return dict(completed=success,api_sql_agree=success,sql_rows=rows,api_rows=api,error=error,
                oracle='independent API readback + PostgreSQL new ID/name/parent',duplicates=len(rows)>1,all_new_sql_rows=new_rows,unexpected_new_resources=len(new_rows)!=1)
