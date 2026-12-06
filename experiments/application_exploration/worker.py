"""Passive instrumentation of production main.run; no action plans or PO changes."""
import argparse
from dataclasses import asdict, is_dataclass
import functools
import hashlib
import json
import os
from pathlib import Path
import re
import time
from urllib.parse import urlsplit

SNAPSHOT = r'''() => {
 const visible=e=>!!(e.getClientRects().length)&&getComputedStyle(e).visibility!=='hidden';
 const css=e=>{if(e.id)return '#'+CSS.escape(e.id);let a=[];for(let n=e;n&&n!==document.body;n=n.parentElement){let s=n.tagName.toLowerCase();if(n.parentElement){const siblings=[...n.parentElement.children].filter(x=>x.tagName===n.tagName);if(siblings.length>1)s+=':nth-of-type('+(siblings.indexOf(n)+1)+')';}a.unshift(s);}return 'body > '+a.join(' > ');};
 const name=e=>e.getAttribute('aria-label')||e.getAttribute('title')||e.querySelector('svg title')?.textContent||e.labels?.[0]?.innerText||e.getAttribute('placeholder')||e.innerText?.trim().slice(0,180)||e.getAttribute('name')||'';
 const elements=[...document.querySelectorAll('a,button,input,textarea,select,summary,[role],[tabindex],[contenteditable=true],[aria-haspopup],svg>title')].filter(visible).map(e=>({selector:css(e),tag:e.tagName.toLowerCase(),role:e.getAttribute('role'),name:name(e),type:e.getAttribute('type'),href:e.getAttribute('href'),classes:typeof e.className==='string'?e.className:'',disabled:!!e.disabled,readonly:!!e.readOnly,value:e.type==='password'?'[REDACTED]':('value' in e?e.value:null),checked:'checked' in e?e.checked:null,expanded:e.getAttribute('aria-expanded'),haspopup:e.getAttribute('aria-haspopup'),controls:e.getAttribute('aria-controls'),owner:e.closest('form,[role=dialog],fieldset')?.tagName||null}));
 return {url:location.href,title:document.title,text:document.body.innerText.slice(0,24000),elements,forms:[...document.forms].map(f=>({selector:css(f),text:f.innerText.slice(0,1500)})),dialogs:[...document.querySelectorAll('[role=dialog],.modal,.popup')].filter(visible).map(e=>({selector:css(e),text:e.innerText.slice(0,3000)}))};
}'''


def main(task_boundary_ready=None):
    parser=argparse.ArgumentParser()
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--seed',type=int,default=20261205)
    args=parser.parse_args(); out=args.output;out.mkdir(parents=True,exist_ok=True)
    from experiments.po_reuse.worker import instrument
    counters,event,stream=instrument(os.environ.get('FORM_EXPERIMENT_GROUP','C'),out,args.seed)
    from infrastructure.browser_drivers import PlaywrightDriver
    from playwright.sync_api import Page,Locator,ElementHandle
    from agent_framework.use_cases import TaskOrchestrator
    from agent_framework.core import ResourcePool
    import core.agent_logic as logic
    import main as agent
    state={'driver':None,'snapshots':0,'seen':set(),'executor_goal':None}
    snapshots=(out/'snapshots.jsonl').open('w',buffering=1)
    def capture(reason, boundary=None):
        d=state['driver']
        if not d or not d._handles:return None
        try:
            data=d.page.evaluate(SNAPSHOT)
            from core.form_objects import probe
            data['po_form']=probe(d.page)
            data.update(id=state['snapshots'],reason=reason,seconds=time.perf_counter())
            if boundary is not None:data['task_boundary']=dict(boundary, snapshot_id=data['id'], page_url=data['url'])
            state['snapshots']+=1
            snapshots.write(json.dumps(data)+'\n')
            if boundary is not None:
                with (out/'task-boundaries.jsonl').open('a') as sink:sink.write(json.dumps(data)+'\n')
            if reason=='browser_close':(out/'final-browser-snapshot.json').write_text(json.dumps(data,indent=2))
            key=hashlib.sha256(json.dumps([data['url'],data['text'],data['elements']],sort_keys=True).encode()).hexdigest()
            if key not in state['seen']:
                state['seen'].add(key)
                if len(state['seen'])<=160:d.page.screenshot(path=str(out/f'state-{data["id"]:05d}.png'))
            return data['id']
        except Exception as exc:
            event('snapshot_error',error=type(exc).__name__)
            if boundary is not None:raise RuntimeError('Task-boundary snapshot capture failed') from exc
    def wrap(cls,name,fn):
        original=getattr(cls,name)
        @functools.wraps(original)
        def call(*a,**kw):return fn(original,*a,**kw)
        setattr(cls,name,call)
    def start(original,driver):
        result=original(driver);state['driver']=driver
        page=driver._handles.page
        if getattr(driver,'_assessment_page',None) is not page:
            driver._assessment_page=page
            token=os.environ.get('PO_EVAL_AUTH_TOKEN')
            if token:
                parsed=urlsplit(os.environ['AUT_ROOT_URL'])
                page.context.add_cookies([dict(name='accessToken',value=token,url=parsed.scheme+'://'+parsed.netloc,sameSite='Strict'),dict(name='accessTokenVersion',value='1',url=parsed.scheme+'://'+parsed.netloc)])
            origin=urlsplit(os.environ['AUT_ROOT_URL']).netloc
            def scope(route):
                url=route.request.url
                if urlsplit(url).scheme in ('http','https') and urlsplit(url).netloc!=origin:
                    event('external_request_blocked',url=url.split('?')[0]);route.abort()
                else:route.continue_()
            page.context.route('**/*',scope)
            page.context.tracing.start(screenshots=True,snapshots=True,sources=True)
            page.on('response',lambda r:event('http_response',method=r.request.method,url=r.url.split('?')[0],status=r.status))
            def websocket(ws):
                state['socket_count']=state.get('socket_count',0)+1
                connection=state['socket_count']
                def sent(payload):
                    match=re.match(r'^42(\d*)(\[.*)$',payload) if isinstance(payload,str) else None
                    if match:
                        try:
                            operation,request=json.loads(match[2]);event('socket_request',connection=connection,operation=operation,route=request.get('url'),data=request.get('data'),ack=match[1])
                        except (ValueError,TypeError,AttributeError):pass
                def received(payload):
                    match=re.match(r'^43(\d+)(\[.*)$',payload) if isinstance(payload,str) else None
                    if match:
                        try:
                            values=json.loads(match[2]);event('socket_ack',connection=connection,ack=match[1],response=values)
                        except ValueError:pass
                ws.on('framesent',sent);ws.on('framereceived',received)
            page.on('websocket',websocket)
            event('runtime',active=driver.page_objects is not None,policy=os.environ.get('PO_RUNTIME_POLICY'),runtime=type(driver.page_objects).__name__)
        return result
    wrap(PlaywrightDriver,'start',start)
    def execute(original,driver,command):
        state['executor_goal']=command.goal_id
        before=capture('before_executor')
        try:
            result=original(driver,command)
            event('assessment_executor',goal=command.goal_id,action=command.action_name,params=command.params,success=bool(result.success),before=before,after=capture('after_executor'))
            return result
        except Exception as exc:
            event('assessment_executor',goal=command.goal_id,action=command.action_name,params=command.params,success=False,error=type(exc).__name__,before=before,after=capture('executor_error'));raise
    wrap(PlaywrightDriver,'execute',execute)
    def observe(original,driver):
        result=original(driver);event('assessment_observer',snapshot=capture('production_observer'));return result
    wrap(PlaywrightDriver,'observe_state',observe)
    # Existing strategies also use the public browser APIs directly. Capture
    # their targets and outcomes; API return success is not workflow success.
    for cls in (Page,Locator,ElementHandle):
        for name in ('click','dblclick','fill','press','select_option','check','uncheck','goto','go_back','reload','drag_to'):
            if not hasattr(cls,name):continue
            def action(original,obj,*a,_name=name,_cls=cls.__name__,**kw):
                before=capture('before_browser_action'); target=str(obj)[:1500]
                element=None
                try:
                    locator=obj.locator(a[0]).first if _cls=='Page' and a and _name not in ('goto','go_back','reload') else obj
                    element=locator.evaluate("e=>({tag:e.tagName.toLowerCase(),role:e.getAttribute('role'),name:e.getAttribute('aria-label')||e.getAttribute('title')||e.querySelector('svg title')?.textContent||e.labels?.[0]?.innerText||e.getAttribute('placeholder')||e.innerText?.trim().slice(0,180)||e.getAttribute('name')||'',classes:typeof e.className==='string'?e.className:'',type:e.type||e.getAttribute('type'),form_id:e.closest('form')?.__poFormId||null,field_selector:e.name?e.tagName.toLowerCase()+'[name='+JSON.stringify(e.name)+'][class='+JSON.stringify(e.className)+']':e.id?'[id='+JSON.stringify(e.id)+']':null,href:e.getAttribute('href'),value:e.type==='password'?'[REDACTED]':e.value,checked:e.checked,controls:e.getAttribute('aria-controls')})")
                except Exception:pass
                try:
                    result=original(obj,*a,**kw)
                    event('assessment_browser_action',api=_cls+'.'+_name,task_id='exploration:'+out.name,source_goal=state['executor_goal'],target=target,args=list(a),element=element,success=True,before=before,after=capture('after_browser_action'));return result
                except Exception as exc:
                    event('assessment_browser_action',api=_cls+'.'+_name,task_id='exploration:'+out.name,source_goal=state['executor_goal'],target=target,args=list(a),element=element,success=False,error=type(exc).__name__,before=before,after=capture('browser_action_error'));raise
            wrap(cls,name,action)
    def plan(original,orchestrator,goal):
        result=original(orchestrator,goal);event('planner',goal=goal,plan=[n.goal for n in result]);return result
    wrap(TaskOrchestrator,'plan',plan)
    def feedback(original,orchestrator,node):
        event('feedback',goal=node.goal,status=node.status.value);return original(orchestrator,node)
    wrap(TaskOrchestrator,'notify_node_status_changed',feedback)
    def resource(original,pool,item):
        event('resource_add',resource_type=item.type);return original(pool,item)
    wrap(ResourcePool,'add',resource)
    fingerprint=logic.observe_and_fingerprint
    def sitemap(loop,browser_state):
        result=fingerprint(loop,browser_state)
        (out/'sitemap.json').write_text(json.dumps({'nodes':{k:asdict(v) for k,v in loop.graph.nodes.items()},'edges':[asdict(e) for e in loop.graph.edges]},default=str,indent=2))
        event('sitemap',fingerprint=result[0],new=result[2],nodes=len(loop.graph.nodes));return result
    logic.observe_and_fingerprint=sitemap
    agent.observe_and_fingerprint=sitemap
    log_plan=agent._log_plan
    def plan_snapshot(ctx):
        result=log_plan(ctx);event('plan_snapshot',step=ctx._current_step,nodes=[dict(goal=n.goal,status=str(n.status),motivation=n.motivation) for n in ctx.plan]);return result
    agent._log_plan=plan_snapshot
    def close(original,driver):
        if driver._handles:
            capture('browser_close')
            try:driver.page.context.tracing.stop(path=str(out/f'browser-trace-{state["snapshots"]}.zip'))
            except Exception as exc:event('trace_error',error=type(exc).__name__)
        return original(driver)
    wrap(PlaywrightDriver,'close',close)
    agent.KNOWLEDGE_BASE_DIR=str(out/'knowledge')
    build=agent._build_context
    def context():
        ctx=build()
        if os.environ.get('PO_EVAL_AUTH_TOKEN'):ctx._has_authenticated=True;ctx._current_role=os.environ.get('ASSESSMENT_ROLE','admin')
        return ctx
    agent._build_context=context
    if task_boundary_ready is not None:task_boundary_ready(capture)
    exit_code=None
    try:exit_code=agent.run()
    finally:
        event('worker_end',exit_code=exit_code)
        (out/'worker.json').write_text(json.dumps(dict(counters,exit_code=exit_code),indent=2))
        snapshots.close();stream.close()
    return exit_code or 0

if __name__=='__main__':raise SystemExit(main())
