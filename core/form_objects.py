"""Trace-derived multi-input forms. No application routes, field names or workflows.

The semantic contract is separate from Dropdown matching. Ownership is a unique
visible form in a dialog. Only explicitly labelled text inputs are supported.
"""
from __future__ import annotations
import hashlib
import json
import uuid
from core.po_context import (Compatibility, Match, SemanticMismatch, context_key,
                             classify_failure, Failure, NetworkEvidence)
from agent_framework import ActionCommand

class FormValidationError(RuntimeError):
    """The executor returned, but the observed form transition did not pass."""


PRE = ['same-page', 'unique-opener', 'form-closed', 'unique-owned-fields', 'component-compatible']
POST = ['ordered-inputs-validated', 'form-closed', 'same-page', 'application-readback-verified']

# Labels survive passive wrappers and name/id changes. Never use page-wide text.
PROBE = r"""() => {
 const visible=e=>e.checkVisibility() && !!(e.offsetWidth||e.offsetHeight);
 const forms=[...document.querySelectorAll('[role="dialog"] form')].filter(visible);
 if(forms.length!==1)return {open:false,ambiguous:forms.length>1,fields:[],buttons:[]};
 const f=forms[0], dialog=f.closest('[role="dialog"]');
 const label=e=>e.getAttribute('aria-label') || (e.labels?.length===1?e.labels[0].textContent.trim():'') ||
   (e.closest('label')?.textContent.trim()) || e.previousElementSibling?.textContent.trim() || e.name || '';
 const selector=e=>e.name?e.tagName.toLowerCase()+'[name='+JSON.stringify(e.name)+'][class='+JSON.stringify(e.className)+']':
   e.id?'[id='+JSON.stringify(e.id)+']':e.getAttribute('aria-label')?'[aria-label='+JSON.stringify(e.getAttribute('aria-label'))+']':null;
 const fields=[...f.querySelectorAll('input,textarea,select')].filter(visible).map(e=>({
   label:label(e),tag:e.tagName.toLowerCase(),type:e.type||'',role:e.getAttribute('role')||'',
   selector:selector(e),disabled:e.disabled,readonly:e.readOnly||false,required:e.required,
   min:e.min||'',max:e.max||'',pattern:e.pattern||'',valid:e.validity?.valid!==false,
   // Only metadata, never raw field values, is serialized.
   sensitive:/password|secret|token|email|phone|address|username|credential/i.test([e.type,e.name,e.autocomplete,label(e)].join(' '))}));
 const buttons=[...f.querySelectorAll('button')].filter(visible).map(e=>({label:e.getAttribute('aria-label')||e.title||e.textContent.trim(),type:e.type,disabled:e.disabled}));
 return {open:true,ambiguous:false,fields,buttons,root_tag:f.tagName.toLowerCase(),root_role:dialog.getAttribute('role'),
   component_id:(f.__poFormId ||= 'form-'+(window.__poFormSeq=(window.__poFormSeq||0)+1)),
   shape:[...f.querySelectorAll('*')].map(e=>e.tagName.toLowerCase()),
   errors:[...f.querySelectorAll('[aria-invalid="true"],[role="alert"]')].some(visible)};
}"""

def probe(page):
    return page.evaluate(PROBE)


def root(page):
    forms=page.locator('[role="dialog"] form:visible')
    if forms.count()!=1:
        raise ValueError('Missing unique owned form')
    return forms


def field(page, label):
    f=root(page)
    candidates=f.locator('input:visible,textarea:visible,select:visible')
    found=[]
    for i, item in enumerate(probe(page)['fields']):
        if item['label']==label:
            found.append(candidates.nth(i))
    if len(found)!=1:
        raise SemanticMismatch('Missing or ambiguous required field: '+label)
    return found[0]


def button(page, label, opened=True):
    scope=root(page) if opened else page
    matches=[]
    candidates=scope.locator('button:visible')
    for i in range(candidates.count()):
        e=candidates.nth(i)
        name=e.get_attribute('aria-label') or e.get_attribute('title') or e.inner_text().strip()
        if name==label:
            matches.append(e)
    if len(matches)!=1:
        raise ValueError('Missing or ambiguous button: '+label)
    return matches[0]


def contract(state):
    return {k:state[k] for k in ('root_tag','root_role','shape','fields','buttons')}


def semantic_contract(c):
    return dict(root_tag=c['root_tag'],root_role=c['root_role'],
        fields=[{k:v for k,v in f.items() if k not in {'selector','valid'}} for f in c['fields']],
        buttons=c['buttons'])


def compare_form(recorded, live, strict=False):
    if not live.get('open') or live.get('ambiguous'):
        return Match(Compatibility.INCOMPATIBLE, {'reason':'missing-unique-form'})
    new=contract(live)
    labels=[f['label'] for f in new['fields']]
    if not labels or len(labels)!=len(set(labels)) or any(f['sensitive'] for f in new['fields']):
        return Match(Compatibility.INCOMPATIBLE, {'reason':'unsafe-field-inventory'})
    if semantic_contract(recorded)!=semantic_contract(new):
        return Match(Compatibility.INCOMPATIBLE, {'reason':'changed-form-contract'})
    if strict and recorded!=new:
        return Match(Compatibility.INCOMPATIBLE, {'reason':'strict-structure-or-selector'})
    # Only passive wrappers may differ; added controls already fail inventory.
    from collections import Counter
    changes=list((Counter(recorded['shape'])-Counter(new['shape'])).elements())+list((Counter(new['shape'])-Counter(recorded['shape'])).elements())
    if any(t not in {'div','span','p','small'} for t in changes):
        return Match(Compatibility.INCOMPATIBLE, {'reason':'changed-interactive-structure'})
    return Match(Compatibility.COMPATIBLE if recorded==new else Compatibility.ADAPTABLE,
                 {'equal-field-contract':True,'unique-form':True,'postconditions-required':True})


class FormAnalyzer:
    @staticmethod
    def segment(actions):
        """Infer boundaries from observed closed->open and open->closed transitions.

        Navigation, task/page discontinuity, failed actions or a second opening
        invalidate the current window. No application step count is prescribed.
        """
        windows=[]; pending=[]
        for a in actions:
            before=a.get('before') or {}; after=a.get('after') or {}
            if pending and (a['sequence']!=pending[-1]['sequence']+1 or
                a['task_id']!=pending[0]['task_id'] or a['page_before']!=pending[-1]['page_after']):
                pending=[]
            if not before.get('open') and after.get('open') and a['action']=='click':
                pending=[a]
            elif pending:
                pending.append(a)
                if before.get('open') and not after.get('open'):
                    windows.append(pending); pending=[]
        return windows

    @staticmethod
    def qualifies(trace):
        actions=trace.get('actions',[])
        windows=FormAnalyzer.segment(actions)
        if len(windows)!=1 or windows[0]!=actions or len(actions)<4:
            return False
        if trace.get('persistence')!='verified':
            return False
        if not all(a.get('execution_success') and a.get('validated') and not a.get('sensitive')
                   and a['page_before']==a['page_after']==actions[0]['page_before'] for a in actions):
            return False
        identities={a.get('component_id') for a in actions}
        if len(identities)!=1:
            return False
        fills=[a for a in actions if a['action']=='fill']
        names=[a['binding']['label'] for a in fills]
        inventory=[f['label'] for f in actions[0]['after']['fields']]
        if len(names)<2 or len(names)!=len(set(names)) or set(names)!=set(inventory):
            return False
        if any(not f['label'] or f['sensitive'] or f['tag'] not in {'input','textarea'} for f in actions[0]['after']['fields']):
            return False
        for a in actions:
            b=a.get('binding',{})
            if a['action'] in {'fill','press'}:
                if b.get('kind')!='field' or b.get('label') not in inventory:
                    return False
                if b.get('parameter')!='field_'+str(inventory.index(b['label'])):
                    return False
            elif a['action']!='click' or b.get('kind') not in {'open','control','submit'}:
                return False
        if actions[-1]['binding']['kind']!='submit':
            return False
        return all(a['parameters']=={'value':'{{'+a['binding']['parameter']+'}}'} for a in fills)


class FormGenerator:
    @staticmethod
    def generate(trace):
        if not FormAnalyzer.qualifies(trace):
            return None
        actions=trace['actions']; parameters=[]; steps=[]
        for a in actions:
            binding=a['binding']; step=dict(action=a['action'],target=binding['kind'],label=binding['label'])
            if a['action']=='fill':
                parameters.append(binding['parameter']);step.update(parameter=binding['parameter'],value='{{'+binding['parameter']+'}}')
            if a['action']=='press':step['key']=a['key']
            steps.append(step)
        c=contract(actions[0]['after'])
        identity=json.dumps([c,steps],sort_keys=True)
        po=dict(id=hashlib.sha256(identity.encode()).hexdigest()[:16],name='ObservedForm',
            component_type='multi-step-form',tags=['form','multi-input'],description='Submit an observed owned form with ordered dynamic fields.',
            features=c,parameters=parameters,locators={a['binding']['parameter']:a['locator'] for a in actions if a['action']=='fill'},
            steps=steps,preconditions=PRE,postconditions=POST,source_trace_id=trace['id'],confidence=.95)
        from core.page_objects import validate_po
        validate_po(po)
        return po


class FormRuntime:
    def __init__(self,runtime):
        self.runtime=runtime;self.context=None;self.last_outcome={};self.last_trace=None

    def execute(self,command,execute):
        ctx=self.context;rt=self.runtime;page=rt.driver.page
        before=probe(page);page_before=rt.page_id();sel=command.params.get('selector','')
        if before.get('open') and ctx.get('owner') and before['component_id']!=ctx['owner']:
            raise SemanticMismatch('Form owner changed during operation')
        target=page.locator(sel);meta=target.evaluate('e=>({tag:e.tagName.toLowerCase(),label:e.getAttribute("aria-label")||e.title||e.textContent.trim()})')
        binding=dict(kind='unsupported',label=meta['label'])
        value=str(command.params.get('value',''))
        if command.action_name in {'fill','press'}:
            for f in before['fields']:
                if target.evaluate('(e,t)=>e===t',field(page,f['label']).element_handle()):
                    # Parameter names derive from trace-observed field order/labels, never task keys.
                    index=[x['label'] for x in before['fields']].index(f['label'])
                    binding=dict(kind='field',label=f['label'],parameter='field_'+str(index));break
        elif command.action_name=='click':
            binding['kind']='control' if before.get('open') else 'open'
        if any(f.get('sensitive') for f in before['fields']):
            raise SemanticMismatch('Sensitive form is outside the supported contract')
        result=execute(command)
        after=probe(page);extra=getattr(result,'extra',{}) or {}
        if after.get('open') and not ctx.get('owner'):ctx['owner']=after['component_id']
        valid=bool(result.success and page_before==rt.page_id() and not extra.get('has_api_failure') and not after.get('ambiguous') and not after.get('errors')
            and (not (before.get('open') and after.get('open')) or before['component_id']==after['component_id']))
        if command.action_name=='fill':
            valid=bool(valid and binding['kind']=='field' and not next(f for f in before['fields'] if f['label']==binding['label'])['disabled']
                and target.input_value()==value and target.evaluate('e=>e.validity.valid'))
        elif command.action_name=='press':
            valid=bool(valid and binding['kind']=='field' and command.params.get('key') in {'ControlOrMeta+A','Backspace'})
        elif before.get('open') and not after.get('open'):
            binding['kind']='submit'
        elif not before.get('open') and after.get('open'):
            binding['kind']='open'
        elif before.get('open') and after.get('open'):
            valid=bool(valid and any(f['disabled'] for f in before['fields']) and all(not f['disabled'] for f in after['fields']))
        else:
            valid=False
        sensitive=any(f.get('sensitive') for f in before['fields']+after['fields'])
        # Source selectors are only metadata. Values are always placeholders.
        locator=sel
        if binding['kind']=='field':
            locator=next(f['selector'] for f in before['fields'] if f['label']==binding['label']) or 'semantic:'+binding['label']
        record=rt.recorder.action(action=command.action_name,task_id=str(command.goal_id),selector=locator,
            before=before,after=after,page_before=page_before,page_after=rt.page_id(),success=result.success,
            validated=valid,parameterized=False,sensitive=sensitive,resource_refs=[],binding=binding,
            parameters={'value':'{{'+binding['parameter']+'}}'} if command.action_name=='fill' and binding['kind']=='field' else {},
            key=command.params.get('key',''),
            component_id=(before if before.get('open') else after).get('component_id',''),
            api_evidence=[dict(method=getattr(r,'method',''),status=getattr(r,'status',0),failed=getattr(r,'failed',False)) for r in extra.get('api_requests',[])],
            application_failure=bool(extra.get('has_api_failure')))
        ctx['actions'].append(record)
        return result

    def operation(self,task,callback,readback,replay=False):
        rt=self.runtime
        self.context={'actions':[]};self.last_trace=None
        trace=dict(id=uuid.uuid4().hex,component_type='multi-step-form',actions=self.context['actions'],replay=replay)
        try:
            with NetworkEvidence(rt.driver.page) as network:
                callback()
            trace['network_evidence']=network.requests
        finally:
            trace['network_evidence']=network.requests
            self.context=None
            try:trace['persistence']=readback()
            except Exception:trace['persistence']='uncertain'
            trace['accepted']=FormAnalyzer.qualifies(trace)
            rt.recorder.save(trace);self.last_trace=trace
        return trace

    def dispatch(self,task,action,target,value=None,key=None):
        token=uuid.uuid4().hex;target.evaluate('(e,t)=>e.setAttribute("data-po-form-binding",t)',token)
        selector='[data-po-form-binding="'+token+'"]'
        params={'selector':selector,'commit_events':False}
        if value is not None:params['value']=value
        if key is not None:params['key']=key
        try:
            result=self.runtime.driver.execute(ActionCommand(task,action,params))
            if not result.success or not self.context['actions'][-1]['validated']:
                raise FormValidationError('Form action failed validation')
        finally:
            self.runtime.driver.page.locator(selector).evaluate_all('(es)=>es.forEach(e=>e.removeAttribute("data-po-form-binding"))')

    def submit(self,data,task,explore,readback,strict=False,boundary=None,identity=None):
        """Replay generated steps or explore. data is keyed by observed field label."""
        rt=self.runtime;page=rt.driver.page;candidate=None;error=None;match=None
        scope=context_key(rt.page_id(),json.dumps(identity,sort_keys=True),{'labels':sorted(data)},'')
        if rt.config.reuse:
            candidates=rt.repository.search(component_type='multi-step-form')
            candidate=next((p for p in candidates if rt.repository.available(p['id'],scope) and identity
                and p['steps'][0]['label']==identity['opener'] and p['steps'][-1]['label']==identity['submit']),None)
        rebound=False
        if candidate:
            def replay():
                nonlocal match,rebound
                # The first action opens non-destructively; exposed contract must be checked before editing.
                for i,step in enumerate(candidate['steps']):
                    state=probe(page)
                    if i==1:
                        match=compare_form(candidate['features'],state,strict)
                        if not match.allowed:raise SemanticMismatch(match.evidence['reason'])
                        rebound=match.classification==Compatibility.ADAPTABLE
                        if set(data)!={s['label'] for s in candidate['steps'] if s['action']=='fill'}:
                            raise SemanticMismatch('Missing or extra data fields')
                    if step['target']=='field':
                        target=field(page,step['label'])
                        if strict and step['action']=='fill':
                            old=candidate['locators'][step['parameter']]
                            target=root(page).locator(old)
                            if target.count()!=1:raise ValueError('Strict selector missing')
                        if step['action']=='fill':self.dispatch(task,'fill',target,str(data[step['label']]))
                        else:self.dispatch(task,'press',target,key=step['key'])
                    else:
                        self.dispatch(task,step['action'],button(page,step['label'],state.get('open',False)))
            try:trace=self.operation(task,replay,readback,True)
            except Exception as exc:error=exc;trace=self.last_trace or {}
            success=trace.get('accepted',False)
            reason='postconditions-passed' if success else classify_failure(trace.get('actions',[]),None if isinstance(error,FormValidationError) else error).value
            if trace.get('persistence')=='uncertain' and trace.get('actions') and trace['actions'][-1]['binding']['kind']=='submit':
                reason=Failure.UNCERTAIN.value
            self.last_outcome=dict(replayed=success,attempted=True,fallback=False,completed=success,
                failure=None if success else reason,dynamic_rebound=rebound,matching=match.evidence if match else {},
                trace_id=trace.get('id'),persistence=trace.get('persistence'))
            rt.repository.replay_result(candidate['id'],success,task,reason,context=scope,evidence=self.last_outcome)
            if boundary:boundary(success,self.last_outcome)
            if success or reason==Failure.UNCERTAIN.value:
                return success
        else:
            self.last_outcome=dict(replayed=False,attempted=False,fallback=False,completed=False,failure='no-generated-po')
            if boundary:boundary(False,self.last_outcome)
        self.last_outcome['fallback']=candidate is not None
        try:
            trace=self.operation(task,explore,readback)
            completed=trace['accepted']
            # Fallback can resume an already-open form, so its trace may not be a new generation window.
            if not completed:
                completed=bool(not probe(page)['open'] and trace['persistence']=='verified' and trace['actions'] and all(a['validated'] for a in trace['actions']))
            if rt.config.generate:
                from core.page_objects import POGenerator
                po=POGenerator.generate(trace)
                if po:rt.repository.save(po)
            self.last_outcome.update(completed=completed,fallback_persistence=trace['persistence'])
            return completed
        except Exception as exc:
            self.last_outcome.update(completed=False,fallback_error=type(exc).__name__)
            return False
