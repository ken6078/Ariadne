"""Passive, privacy-limited measurement around the unchanged main.run loop.

No application selector, endpoint reader, workflow task, action choice or success
fact is supplied here. Authentication is an isolated starting-session fixture.
"""
import argparse
from collections import Counter,deque
from contextvars import ContextVar
import functools
import hashlib
import json
import os
from pathlib import Path
import random
import re
import sys
import time
from urllib.parse import urlsplit,quote


class LogBuffer:
    encoding='utf-8'
    def __init__(self):self.chunks=deque();self.size=0;self.truncated=False
    def write(self,text):
        self.chunks.append(str(text));self.size+=len(str(text))
        while self.size>4*1024*1024 and self.chunks:
            self.size-=len(self.chunks.popleft());self.truncated=True
        return len(str(text))
    def flush(self):pass
    def isatty(self):return False
    def text(self):return ''.join(self.chunks)


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',required=True,type=Path);p.add_argument('--seed',type=int,default=20261207)
    args=p.parse_args();out=args.output;out.mkdir(parents=True,exist_ok=True)
    random.seed(args.seed)
    known={v for k,v in os.environ.items() if re.search('API_KEY|TOKEN|PASSWORD',k,re.I) and len(v)>=4}
    known.update({'Evaluation!234','po-evaluation@selab.test'})
    def redact(text):
        for value in sorted(known,key=len,reverse=True):
            text=text.replace(value,'[REDACTED]').replace(quote(value,safe=''),'[REDACTED]')
        return text
    def clean(value,key=''):
        if key=='input_values' and isinstance(value,dict):return {k:'[INPUT]' for k in value}
        if isinstance(value,str):return redact(value)
        if isinstance(value,dict):return {k:clean(v,k) for k,v in value.items()}
        if isinstance(value,(tuple,list)):return [clean(v) for v in value]
        return value
    counters=Counter();actions=Counter();apis=Counter();events=[];routes=set()
    driver_depth=ContextVar('driver_depth',default=0);browser_depth=ContextVar('browser_depth',default=0)
    generation_depth=ContextVar('generation_depth',default=0)
    started=time.monotonic();holder={}
    def event(kind,**data):
        if len(events)<10000:events.append(dict(kind=kind,seconds=round(time.monotonic()-started,3),**data))
    def wrap(cls,name,callback):
        original=getattr(cls,name)
        @functools.wraps(original)
        def call(*a,**kw):return callback(original,*a,**kw)
        setattr(cls,name,call)
    stdout,stderr=sys.stdout,sys.stderr;buffer=LogBuffer();sys.stdout=sys.stderr=buffer
    code=None;error=None
    source_files=['main.py','infrastructure/browser_drivers.py','core/page_objects.py','core/po_runtime.py',
        'core/automatic_workflows.py','core/observed_readback.py','core/workflow_objects.py',
        'core/workflow_capture.py','core/workflow_journal.py','strategies/workflow_tasks.py','strategies/observed_exploration.py',
        'experiments/crawler_po/worker.py','experiments/crawler_po/acceptance.py']
    source_hashes={p:hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in source_files}
    try:
        from infrastructure.browser_drivers import PlaywrightDriver
        from playwright.sync_api import Page,Locator,ElementHandle
        from core.page_objects import _SECRET
        from core.data_recorder import DataRecorder
        from core.workflow_objects import WorkflowGenerator
        def start(original,driver):
            result=original(driver);holder['driver']=driver
            page=driver._handles.page
            if getattr(driver,'_crawler_fixture_page',None) is not page:
                driver._crawler_fixture_page=page
                token=os.environ.get('CRAWLER_FIXTURE_TOKEN')
                if token:
                    page.context.add_cookies([dict(name='accessToken',value=token,url=os.environ['AUT_ROOT_URL']),dict(name='accessTokenVersion',value='1',url=os.environ['AUT_ROOT_URL'])])
                allowed=urlsplit(os.environ['AUT_ROOT_URL']).netloc
                def scope(route):
                    target=urlsplit(route.request.url)
                    if target.scheme in {'http','https'} and target.netloc!=allowed:route.abort()
                    else:route.continue_()
                page.context.route('**/*',scope)
            return result
        wrap(PlaywrightDriver,'start',start)
        def execute(original,driver,command):
            token=driver_depth.set(driver_depth.get()+1)
            counters['driver_commands']+=1;actions[command.action_name]+=1
            try:
                result=original(driver,command)
                counters['driver_successes']+=bool(result.success)
                event('driver_action',action=command.action_name,success=bool(result.success))
                return result
            finally:driver_depth.reset(token)
        wrap(PlaywrightDriver,'execute',execute)
        def observe(original,driver):
            state=original(driver);counters['observations']+=1
            # URL families are observation data, not navigation instructions.
            route=urlsplit(state.get('url','')).path
            route=re.sub(r'/[0-9]+(?=/|$)','/:id',route)
            routes.add(route)
            event('observer',route_family=route,available_keys=sorted(state))
            return state
        wrap(PlaywrightDriver,'observe_state',observe)
        for cls in (Page,Locator,ElementHandle):
            for name in ('click','dblclick','fill','press','select_option','check','uncheck','goto','go_back','reload','drag_to'):
                if not hasattr(cls,name):continue
                def browser(original,obj,*a,_name=name,_cls=cls.__name__,**kw):
                    top=browser_depth.get()==0;depth=browser_depth.set(browser_depth.get()+1)
                    if top and _name=='fill':
                        try:
                            target=obj.locator(a[0]) if _cls=='Page' else obj
                            sensitive=target.evaluate("e=>[e.type,e.name,e.id,e.autocomplete,e.getAttribute('aria-label')].join(' ')")
                            value=a[1] if _cls=='Page' and len(a)>1 else a[0] if a else kw.get('value','')
                            if _SECRET.search(sensitive) and isinstance(value,str) and len(value)>=4:known.add(value)
                        except Exception:pass
                    try:
                        result=original(obj,*a,**kw)
                        if top:
                            scope='in_driver' if driver_depth.get() else 'direct_browser'
                            counters[scope+'_actions']+=1;apis[_cls+'.'+_name]+=1
                            event('browser_action',api=_cls+'.'+_name,scope=scope,success=True)
                        return result
                    except Exception:
                        if top:counters['browser_failures']+=1;event('browser_action',api=_cls+'.'+_name,success=False)
                        raise
                    finally:browser_depth.reset(depth)
                wrap(cls,name,browser)
        def generate(original,generator,index):
            counters['workflow_generation_requests']+=1
            before=generator.calls;token=generation_depth.set(generation_depth.get()+1)
            try:
                result=original(generator,index)
                counters['workflow_backend_calls']+=generator.calls-before
                event('workflow_generation',candidates=len(result),status=generator.report.get('status'))
                return result
            finally:generation_depth.reset(token)
        wrap(WorkflowGenerator,'generate',generate)
        import core.llm_service as service
        # Passive call metadata distinguishes configured features from model use.
        purpose=ContextVar('crawler_llm_purpose',default='other')
        for method in ('generate_form_values','diagnose_and_plan','supervise_transition',
                       'check_exploration_completeness','detect_business_logic',
                       'generate_adversarial_combos','infer_interaction_recipes',
                       'interpret_post_submit','diagnose_reactive','review_family_audit'):
            def service_call(original,obj,*a,_method=method,**kw):
                counters['llm_service_'+_method+'_attempts']+=1
                token=purpose.set(_method)
                try:
                    result=original(obj,*a,**kw)
                    counters['llm_service_'+_method+'_nonempty']+=bool(result)
                    return result
                finally:purpose.reset(token)
            wrap(service.LLMFormService,method,service_call)
        def model_call(original,obj,*a,**kw):
            label='workflow_generation' if generation_depth.get() else purpose.get()
            counters['llm_chat_'+label+'_calls']+=1
            tick=time.monotonic();error=None
            try:
                result=original(obj,*a,**kw)
                counters['llm_chat_'+label+'_successes']+=1
                return result
            except Exception as exc:
                error=type(exc).__name__
                counters['llm_chat_'+label+'_errors']+=1
                raise
            finally:
                # No prompts, responses, URLs, input values or credentials here.
                item=dict(purpose=label,seconds=round(time.monotonic()-tick,3),
                          error_type=error,elapsed=round(time.monotonic()-started,3))
                with (out/'llm-calls.jsonl').open('a') as log:
                    log.write(json.dumps(item)+'\n')
        wrap(service._OpenAIBackend,'chat',model_call)
        build_backend=service._build_backend
        def audited_backend():
            backend=build_backend()
            if generation_depth.get():
                from examples.page_objects.workflow_llm_audit import WorkflowAuditBackend
                counters['workflow_backend_instances']+=1
                backend=WorkflowAuditBackend(backend,out/'llm'/('backend-'+str(counters['workflow_backend_instances']).zfill(3)))
            return backend
        service._build_backend=audited_backend
        # Sanitization only at export; planning/decisions retain their original data.
        def save(original,recorder,path):
            previous=recorder.__dict__;recorder.__dict__=clean(previous)
            try:return original(recorder,path)
            finally:recorder.__dict__=previous
        wrap(DataRecorder,'save_all',save)
        import main as agent
        agent.KNOWLEDGE_BASE_DIR=str(out/'knowledge')
        atomic=agent._write_json_atomic
        agent._write_json_atomic=lambda path,value,*a,**kw:atomic(path,clean(value),*a,**kw)
        build=agent._build_context
        def context():
            ctx=build();holder['ctx']=ctx
            if os.environ.get('CRAWLER_FIXTURE_TOKEN'):ctx._has_authenticated=True
            return ctx
        agent._build_context=context
        code=agent.run()
    except BaseException as exc:
        error=type(exc).__name__
    finally:
        sys.stdout,sys.stderr=stdout,stderr
        (out/'agent.log').write_text(redact(buffer.text()))
        ctx=holder.get('ctx');driver=holder.get('driver')
        repo=getattr(getattr(driver,'page_objects',None),'repository',None)
        entries=list(repo.entries.values()) if repo else []
        statuses=Counter(e['definition'].get('lifecycle',{}).get('status','legacy') for e in entries)
        summary=dict(exit_code=code,error_type=error,source_sha256=source_hashes,
            source_unchanged=all(hashlib.sha256(Path(p).read_bytes()).hexdigest()==v for p,v in source_hashes.items()),counters=dict(counters),driver_action_types=dict(actions),
            browser_api_types=dict(apis),observed_route_families=sorted(routes),
            definitions=len(entries),lifecycle_counts=dict(statuses),
            successful_reuses=sum(e.get('successes',0) for e in entries),
            failed_reuses=sum(e.get('failures',0) for e in entries),
            agent_steps=getattr(ctx,'_current_step',None),
            termination_reason=getattr(ctx,'_termination_reason',None),log_truncated=buffer.truncated,
            seconds=time.monotonic()-started)
        (out/'worker.json').write_text(json.dumps(summary,indent=2)+'\n')
        with (out/'events.jsonl').open('w') as stream:
            for row in events:stream.write(json.dumps(row)+'\n')
        print(json.dumps(summary))
    return 0 if code in (0,None) and error is None else 2


if __name__=='__main__':raise SystemExit(main())
