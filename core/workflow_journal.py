"""In-memory journal for UI operations performed inside strategy JavaScript.

The journal is active only during a Python evaluate call. Raw identities and values
are consumed immediately; only hashed identities and allowlisted contracts persist.
It is an observation source, never independent business-result evidence.
"""
import copy

from core.workflow_objects import digest, validate_index
from core.observed_readback import origin

SETUP = r'''() => {
 if (!window.__ariadneWorkflowJournal) {
  const j = {active:false, events:[], overflow:false};
  const push = (e,action,value) => {
   if (!j.active || !(e instanceof Element)) return;
   if (j.events.length >= 128) {j.overflow=true;return;}
   const sensitive=e.type==='password' || /password|passwd|secret|token|auth|credential|email|username|account|phone|address/i.test(
    [e.name,e.id,e.autocomplete,e.getAttribute('aria-label')].join(' '));
   const contract={tag:e.tagName.toLowerCase(),type:e.type||'',role:e.getAttribute('role')||'',sensitive};
   const identity=[contract.tag,contract.type,e.name||'',e.getAttribute('aria-label')||e.title||
    (e.labels?.length===1?e.labels[0].textContent:'')||e.placeholder||
    (e.tagName==='BUTTON'?(e.innerText||''):''),typeof e.className==='string'?e.className:''];
   j.events.push({action,contract,identity:sensitive?null:identity,value:sensitive?null:value,owner:e.closest('[data-auto-scope]')?.getAttribute('data-auto-scope')||null});
  };
  document.addEventListener('click', ev => push(ev.target.closest('button,a,input,select,textarea,[role=button],[role=option]')||ev.target,'click'),true);
  document.addEventListener('keydown', ev => push(ev.target,'press',ev.key),true);
  for (const cls of [HTMLInputElement, HTMLTextAreaElement, HTMLSelectElement]) {
   const d=Object.getOwnPropertyDescriptor(cls.prototype,'value');
   if (!d?.set) continue;
   Object.defineProperty(cls.prototype,'value',{...d,set(v){d.set.call(this,v);push(this,cls===HTMLSelectElement?'select_option':'fill',this.value);}});
  }
  window.__ariadneWorkflowJournal=j;
 }
 const j=window.__ariadneWorkflowJournal;j.events=[];j.overflow=false;j.active=true;
}'''
TAKE = '''() => {const j=window.__ariadneWorkflowJournal;if(!j)return null;j.active=false;const result={events:j.events,overflow:j.overflow};j.events=[];return result;}'''


def capture(runtime, execute):
    page=runtime.page
    if runtime.pending and runtime.pending['index']['aut']!=digest(origin(page.url)):
        runtime.abandon('origin-boundary')
    runtime.network.drain()
    # Freeze evidence before evaluation, not after its network mutations.
    boundary=bool(runtime.pending and runtime.pending.get('navigation_pending'))
    provisional=runtime._new_scope('browser-observed') if runtime.pending is None or boundary else None
    opened=runtime.form_ids()-runtime.pending.get('before_forms',set()) if boundary else set()
    try:
        page.evaluate(SETUP)
    except Exception:
        runtime.abandon('javascript-journal-unavailable')
        return execute()
    try:
        result=execute()
    except BaseException:
        try: page.evaluate(TAKE)
        except Exception: pass
        runtime.abandon('javascript-execution-failed')
        raise
    try:
        journal=page.evaluate(TAKE)
    except Exception:
        runtime.abandon('javascript-document-boundary')
        return result
    if (not isinstance(journal,dict) or not isinstance(journal.get('events'),list)
            or type(journal.get('overflow')) is not bool or len(journal['events'])>128):
        runtime.abandon('javascript-document-boundary')
        return result
    if journal['overflow']:
        runtime.abandon('javascript-journal-limit')
        return result
    if not journal['events']: return result
    if boundary and runtime.pending:
        owner=journal['events'][0].get('owner')
        if owner and owner in opened:
            runtime.pending.pop('navigation_pending',None)
            runtime.pending['form_owner']=owner
            runtime.pending['opened_groups']=opened
        else:
            runtime.abandon('navigation-boundary')
    if runtime.pending is None: runtime.pending=provisional
    for event in journal['events']:
        try:
            if event['contract']['sensitive']: raise ValueError('sensitive')
            original=runtime.pending
            scope=dict(original,index=copy.deepcopy(original['index']),bindings=dict(original['bindings']),values=dict(original['values']))
            binding=dict(contract=event['contract'],identity=digest(event['identity']))
            ref=next((r for r,b in scope['bindings'].items() if b==binding),None)
            if ref is None:
                ref='t'+str(len(scope['bindings']))
                scope['bindings'][ref]=binding
                scope['index']['targets'][ref]=binding['contract']
            action=dict(id='a'+str(len(scope['index']['actions'])),action=event['action'],target_ref=ref,execution_success=True)
            if event['action'] in {'fill','select_option'}:
                if not isinstance(event['value'],str) or len(event['value'])>2048: raise ValueError('unsupported-input')
                parameter='p'+str(len(scope['values']))
                scope['values'][parameter]=event['value']
                scope['index']['parameters'][parameter]={'secret':False}
                action['parameter_ref']=parameter
            if event['action']=='press': action['key']=event['value']
            scope['index']['actions'].append(action)
            validate_index(scope['index'])
            runtime.pending=scope
        except Exception:
            runtime.abandon('unsupported-javascript-action')
            break
    runtime.flush()
    return result
