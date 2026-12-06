import json
from copy import deepcopy
from types import SimpleNamespace

import pytest

from experiments.abc_harness.boundary import TerminalCapture, evaluate_boundary
from experiments.abc_harness.protocol import task


def evidence(tmp_path, method='A'):
    spec=task('list','http://task.test','/boards/7','Requested','cold')
    meta=dict(trial_id=str(tmp_path.resolve()),method=method,workflow='list',task_id=spec['goal'],
              terminal_status='SUCCESS',task_completed_at='2026-12-06T12:00:00+00:00',snapshot_id=4,page_url=spec['start_url'])
    snap=dict(id=4,url=spec['start_url'],task_boundary=meta,
              po_form=dict(open=True,ambiguous=False,root_tag='form',root_role='',input_reset=True,
                           component_id='form-1',fields=[dict(label='Enter list name...')]),
              elements=[dict(name='Enter list name...',tag='textarea',owner='FORM',value='',disabled=False)])
    events=[dict(kind='assessment_browser_action',success=True,source_goal=spec['goal'],api='Page.click',after=3,
                 element=dict(name='Add list',type='submit',form_id='form-1'))]
    return spec,snap,events


@pytest.mark.parametrize('method',list('ABC'))
@pytest.mark.parametrize('mutation',['valid','closed','uncleared','persistence-failed','runtime-failed','missing','wrong-board','no-submit','wrong-task','duplicate'])
def test_shared_boundary_rules(tmp_path,method,mutation):
    spec,snap,events=evidence(tmp_path,method)
    oracle=dict(completed=True,api_sql_agree=True)
    report=dict(completed=True)
    if mutation=='closed':snap['po_form']['open']=False
    if mutation=='uncleared':snap['elements'][0]['value']='Requested'
    if mutation=='persistence-failed':oracle['completed']=False
    if mutation=='runtime-failed':report['completed']=False;snap['task_boundary']['terminal_status']='FAILED'
    if mutation=='wrong-board':snap['url']='http://task.test/boards/8'
    if mutation=='no-submit':events=[]
    if mutation=='wrong-task':snap['task_boundary']['task_id']='other'
    if mutation!='missing':
        (tmp_path/'task-boundaries.jsonl').write_text((json.dumps(snap)+'\n')*(2 if mutation=='duplicate' else 1))
    # The final snapshot has no form. It must never supply boundary evidence.
    (tmp_path/'snapshots.jsonl').write_text(json.dumps(snap)+'\n'+json.dumps(dict(id=5,url='http://task.test/profile',po_form=dict(open=False)))+'\n')
    result=evaluate_boundary(tmp_path,method,'list',spec,report,oracle,events)
    assert result['qualified'] is (mutation=='valid')
    if mutation in ('missing','wrong-task','duplicate'):assert result['evaluation_error']


def test_capture_requires_terminal_and_rejects_missing_snapshot(tmp_path):
    recorder=TerminalCapture(tmp_path,'A',lambda *a,**kw:None)
    node=SimpleNamespace(goal='goal',status=SimpleNamespace(value='ACTIVE'),motivation='form-task:'+json.dumps(dict(readback_kind='list-creation')))
    recorder.record(node)
    assert not recorder.records
    node.status.value='SUCCESS'
    with pytest.raises(RuntimeError,match='Missing task-boundary'):recorder.record(node)


def test_browser_capture_separate_tasks_and_later_navigation(tmp_path):
    from playwright.sync_api import sync_playwright
    from experiments.application_exploration.worker import SNAPSHOT
    from core.form_objects import probe
    with sync_playwright() as pw:
        browser=pw.chromium.launch(headless=True,args=['--no-sandbox'])
        page=browser.new_page()
        page.set_content('<form><textarea placeholder="Enter list name..."></textarea><button type="submit">Add list</button></form>')
        snapshots=[]
        def capture(reason,boundary):
            snap=page.evaluate(SNAPSHOT)
            snap.update(id=len(snapshots),reason=reason,po_form=probe(page))
            snap['task_boundary']=dict(boundary,snapshot_id=snap['id'],page_url=snap['url'])
            snapshots.append(deepcopy(snap))
            with (tmp_path/'task-boundaries.jsonl').open('a') as stream:stream.write(json.dumps(snap)+'\n')
            return snap['id']
        recorder=TerminalCapture(tmp_path,'A',capture)
        for goal in ('first','second'):
            node=SimpleNamespace(goal=goal,status=SimpleNamespace(value='SUCCESS'),motivation='form-task:'+json.dumps(dict(readback_kind='list-creation')))
            recorder.record(node)
        page.goto('about:blank')
        assert not probe(page)['open']
        assert all(s['po_form']['open'] and s['po_form']['input_reset'] for s in snapshots)
        assert [s['task_boundary']['task_id'] for s in snapshots]==['first','second']
        assert len(recorder.records)==2
        browser.close()
