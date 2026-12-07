import json
import pytest
from core.workflow_objects import digest
from examples.page_objects.workflow_llm_audit import WorkflowAuditBackend


def source():
    return dict(id='0'*32, aut=digest('fixture'), actions=[dict(id='a0', action='click', target_ref='t0', execution_success=True)],
                targets={'t0':dict(tag='button',type='button',role='',sensitive=False)}, parameters={}, evidence=[])


def test_records_exact_request_and_reply(tmp_path):
    reply='  {"candidates": [], "abstain": "insufficient"}\n'
    class Backend:
        def chat(self,system,user,**kwargs):
            assert system=='rules' and user==json.dumps(source())
            assert kwargs=={'temperature':0.0,'max_tokens':4096}
            return reply
    directory=tmp_path/'llm'
    backend=WorkflowAuditBackend(Backend(),directory)
    assert backend.chat('rules',json.dumps(source()),temperature=0.0,max_tokens=4096)==reply
    request=json.loads((directory/'call-0001.request.json').read_text())
    meta=json.loads((directory/'call-0001.meta.json').read_text())
    assert request['messages']==[{'role':'system','content':'rules'},{'role':'user','content':json.dumps(source())}]
    assert (directory/'call-0001.response.txt').read_text()==reply
    assert meta['call_id']==request['call_id'] and meta['status']=='returned'
    with pytest.raises(FileExistsError):WorkflowAuditBackend(Backend(),directory)


def test_rejects_raw_data_and_never_saves_credential_or_exception_body(tmp_path,monkeypatch):
    secret='credential-not-for-the-log'
    monkeypatch.setenv('OPENAI_API_KEY',secret)
    class Backend:
        def chat(self,*args,**kwargs):raise RuntimeError(secret)
    directory=tmp_path/'llm';backend=WorkflowAuditBackend(Backend(),directory)
    with pytest.raises(ValueError):backend.chat('rules',json.dumps(dict(source(),input_value=secret)))
    assert not list(directory.iterdir())
    with pytest.raises(RuntimeError):backend.chat('rules',json.dumps(source()))
    assert not (directory/'call-0001.response.txt').exists()
    assert all(secret not in p.read_text() for p in directory.iterdir())
    class UnsafeReply:
        def chat(self,*args,**kwargs):return secret
    backend=WorkflowAuditBackend(UnsafeReply(),tmp_path/'unsafe')
    with pytest.raises(ValueError):backend.chat('rules',json.dumps(source()))
    assert all(secret not in p.read_text() for p in (tmp_path/'unsafe').iterdir())
