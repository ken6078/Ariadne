"""Trace-derived multi-input forms. No application routes, field names or workflows.

The semantic contract is separate from Dropdown matching. Ownership is a unique
visible form. Only explicitly labelled text inputs are supported.
"""
from __future__ import annotations
import hashlib
import json
from urllib.parse import urlsplit
import uuid
from core.po_context import (Compatibility, Match, SemanticMismatch, context_key,
                             classify_failure, Failure, NetworkEvidence)
from agent_framework import ActionCommand
from core.semantic_identity import form_candidate_identity
from core.live_semantics import source_reference

class FormValidationError(RuntimeError):
    """The executor returned, but the observed form transition did not pass."""


PRE = ['same-page', 'unique-opener', 'form-closed', 'unique-owned-fields', 'component-compatible']
POST = ['ordered-inputs-validated', 'form-closed', 'same-page', 'application-readback-verified']

# Labels survive passive wrappers and name/id changes. Never use page-wide text.
PROBE = r"""() => {
 const visible=e=>e.checkVisibility() && !!(e.offsetWidth||e.offsetHeight);
 const dialogs=[...document.querySelectorAll('[role="dialog"] form')].filter(visible);
 const forms=dialogs.length?dialogs:[...document.forms].filter(f=>visible(f) &&
   [...f.querySelectorAll('input,textarea')].some(visible) && f.querySelector('button[type="submit"]'));
 if(forms.length!==1)return {open:false,ambiguous:forms.length>1,fields:[],buttons:[]};
 const f=forms[0], dialog=f.closest('[role="dialog"]');
 const label=e=>e.getAttribute('aria-label') || (e.labels?.length===1?e.labels[0].textContent.trim():'') ||
   (e.closest('label')?.textContent.trim()) || e.getAttribute('placeholder') || e.previousElementSibling?.textContent.trim() || e.name || '';
 const selector=e=>e.name?e.tagName.toLowerCase()+'[name='+JSON.stringify(e.name)+'][class='+JSON.stringify(e.className)+']':
   e.id?'[id='+JSON.stringify(e.id)+']':e.getAttribute('aria-label')?'[aria-label='+JSON.stringify(e.getAttribute('aria-label'))+']':null;
 const auxiliary=e=>!!e.closest('[aria-haspopup]');
 const describe=e=>({
   label:label(e),tag:e.tagName.toLowerCase(),type:e.type||'',role:e.getAttribute('role')||'',
   selector:selector(e),disabled:e.disabled,readonly:e.readOnly||false,required:e.required,
   min:e.min||'',max:e.max||'',pattern:e.pattern||'',valid:e.validity?.valid!==false,
   // Only metadata, never raw field values, is serialized.
   sensitive:/password|secret|token|email|phone|address|username|credential/i.test([e.type,e.name,e.autocomplete,label(e)].join(' '))});
 const inputs=[...f.querySelectorAll('input,textarea,select')].filter(visible);
 const fields=inputs.filter(e=>!auxiliary(e)).map(describe);
 const auxiliary_fields=inputs.filter(auxiliary).map(e=>({...describe(e),value:e.value ? '[nonempty]' : '',
   expanded:e.closest('[aria-haspopup]').getAttribute('aria-expanded'),
   popup:e.closest('[aria-haspopup]').getAttribute('aria-haspopup')}));
 const buttons=[...f.querySelectorAll('button')].filter(visible).map(e=>({label:e.getAttribute('aria-label')||e.title||e.textContent.trim(),type:e.type,disabled:e.disabled}));
 return {open:true,ambiguous:false,fields,buttons,root_tag:f.tagName.toLowerCase(),root_role:dialog?.getAttribute('role')||'',
   ...(!dialog?{input_reset:inputs.filter(e=>!auxiliary(e)).every(e=>e.value==='')}:{}),
   component_id:(f.__poFormId ||= 'form-'+(window.__poFormSeq=(window.__poFormSeq||0)+1)),
   shape:[...f.querySelectorAll('*')].map(e=>e.tagName.toLowerCase()),
   ...(auxiliary_fields.length?{auxiliary_fields}:{}),
   errors:[...f.querySelectorAll('[aria-invalid="true"],[role="alert"]')].some(visible)};
}"""

def probe(page):
    return page.evaluate(PROBE)


def root(page):
    state=probe(page)
    if not state.get('open') or state.get('ambiguous'):
        raise ValueError('Missing unique owned form')
    forms=page.locator('form:visible')
    forms=next((forms.nth(i) for i in range(forms.count())
                if forms.nth(i).evaluate('(e,id)=>e.__poFormId===id',state['component_id'])),None)
    if forms is None:
        raise ValueError('Missing unique owned form')
    return forms


def field(page, label):
    f=root(page)
    candidates=f.locator('input:visible,textarea:visible,select:visible').locator('xpath=self::*[not(ancestor::*[@aria-haspopup])]')
    found=[]
    for i, item in enumerate(probe(page)['fields']):
        if item['label']==label:
            found.append(candidates.nth(i))
    if len(found)!=1:
        raise SemanticMismatch('Missing or ambiguous required field: '+label)
    return found[0]


def button(page, label, opened=True, features=None):
    scope=root(page) if opened else page
    matches=[]
    candidates=scope.locator('button:visible')
    for i in range(candidates.count()):
        e=candidates.nth(i)
        name=e.get_attribute('aria-label') or e.get_attribute('title') or e.inner_text().strip()
        if name==label:
            if features:
                actual=e.evaluate('e=>({tag:e.tagName.toLowerCase(),type:e.type||"",classes:typeof e.className==="string"?e.className:""})')
                if actual!=features:continue
            matches.append(e)
    if len(matches)!=1:
        raise ValueError('Missing or ambiguous button: '+label)
    return matches[0]


def contract(state):
    return {k:state[k] for k in ('root_tag','root_role','shape','fields','buttons','auxiliary_fields') if k in state}


def semantic_contract(c):
    return dict(root_tag=c['root_tag'],root_role=c['root_role'],
        fields=[{k:v for k,v in f.items() if k not in {'selector','valid'}} for f in c['fields']],
        buttons=c['buttons'],auxiliary_fields=c.get('auxiliary_fields',[]))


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


def is_submission(action):
    return action.get('binding',{}).get('kind')=='submit' or (
        action.get('action')=='press' and action.get('key')=='Enter' and
        action.get('binding',{}).get('kind')=='field' and
        action.get('before',{}).get('open') and (not action.get('after',{}).get('open') or
        action.get('before',{}).get('root_role')==''))


def inline_completion(actions, completion):
    """UI reset is supporting evidence; independent persistence is still mandatory."""
    if not actions or not completion or completion.get('form_state')!='open-reset':return False
    last=actions[-1];after=last.get('after',{})
    return bool(completion.get('context_url') and after.get('open') and after.get('input_reset') is True
                and after.get('root_role')=='' and is_submission(last)
                and all(a.get('page_url_before',completion['context_url'])==a.get('page_url_after',completion['context_url'])==completion['context_url'] for a in actions)
                and all(a['page_before']==a['page_after']==actions[0]['page_before'] for a in actions))


class FormAnalyzer:
    @staticmethod
    def segment(actions):
        """Infer windows from reveal and owned submission/closure transitions.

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
                if before.get('open') and (not after.get('open') or is_submission(a)):
                    windows.append(pending); pending=[]
        return windows

    @staticmethod
    def qualifies(trace):
        actions=trace.get('actions',[])
        windows=FormAnalyzer.segment(actions)
        if len(windows)!=1 or windows[0]!=actions or len(actions)<3:
            return False
        if trace.get('persistence')!='verified':
            return False
        if (actions[-1].get('after',{}).get('open') or actions[0]['after'].get('root_role')=='') and not inline_completion(actions,trace.get('completion')):
            return False
        if not all(a.get('execution_success') and a.get('validated') and not a.get('sensitive') and not a.get('application_failure')
                   and a['page_before']==actions[0]['page_before']
                   and (a['page_after']==a['page_before'] or (a is actions[-1] and trace.get('completion',{}).get('destination_template') and trace.get('navigation_verified'))) for a in actions):
            return False
        identities={a.get('component_id') for a in actions}
        if len(identities)!=1 or not next(iter(identities), None):
            return False
        fills=[a for a in actions if a['action']=='fill']
        names=[a['binding']['label'] for a in fills]
        inventory=[f['label'] for f in actions[0]['after']['fields']]
        if len(names)<1 or len(names)!=len(set(names)) or set(names)!=set(inventory):
            return False
        def inventory_contract(state):
            return [{k:v for k,v in f.items() if k not in {'valid','disabled'}} for f in state.get('fields',[])]
        expected_inventory=inventory_contract(actions[0]['after'])
        auxiliary=actions[0]['after'].get('auxiliary_fields',[])
        if any(f.get('sensitive') or f.get('expanded')!='false' or f.get('value') for f in auxiliary):return False
        for action in actions[1:]:
            for state in (action.get('before',{}),action.get('after',{})):
                if state.get('open') and (state.get('root_role')!=actions[0]['after'].get('root_role') or state.get('auxiliary_fields',[])!=auxiliary or inventory_contract(state)!=expected_inventory):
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
        if not is_submission(actions[-1]):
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
        identity=json.dumps([c,steps,trace.get('completion')]+([{k:actions[0]['actual_target'][k] for k in ('tag','type','classes')}] if 'classes' in actions[0].get('actual_target',{}) else []),sort_keys=True)
        po=dict(id=hashlib.sha256(identity.encode()).hexdigest()[:16],name='ObservedForm',
            component_type='multi-step-form',tags=['form','multi-input'],description='Open '+actions[0]['binding']['label']+', fill '+', '.join(a['binding']['label'] for a in actions if a['action']=='fill')+', then submit '+actions[-1]['binding']['label']+' and verify application readback.',
            features=c,parameters=parameters,locators={a['binding']['parameter']:a['locator'] for a in actions if a['action']=='fill'},
            steps=steps,preconditions=PRE,postconditions=POST,source_trace_id=trace['id'],confidence=.95)
        meta=actions[0].get('actual_target',{})
        if 'classes' in meta:
            po['opener_features']={k:meta[k] for k in ('tag','type','classes')}
        if trace.get('completion'):
            po['completion']=trace['completion']
            if trace['completion'].get('form_state')=='open-reset':
                po['postconditions']=[p if p!='form-closed' else 'owned-form-open-reset' for p in POST]
                po['preconditions']=PRE+['observed-page-context']
            else:po['postconditions']=[p if p!='same-page' else 'observed-navigation-verified' for p in POST]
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
        target=page.locator(sel);meta=target.evaluate('e=>({tag:e.tagName.toLowerCase(),label:e.getAttribute("aria-label")||e.title||e.textContent.trim(),type:e.type||"" ,classes:typeof e.className==="string"?e.className:""})')
        target_owned=bool(before.get('open') and target.evaluate('(e,f)=>e.closest("form")===f',root(page).element_handle()))
        binding=dict(kind='unsupported',label=meta['label'])
        value=str(command.params.get('value',''))
        if command.action_name in {'fill','press'} and target_owned:
            for f in before['fields']:
                if target.evaluate('(e,t)=>e===t',field(page,f['label']).element_handle()):
                    # Parameter names derive from trace-observed field order/labels, never task keys.
                    index=[x['label'] for x in before['fields']].index(f['label'])
                    binding=dict(kind='field',label=f['label'],parameter='field_'+str(index));break
        elif command.action_name=='click':
            binding['kind']='control' if before.get('open') else 'open'
        if any(f.get('sensitive') for f in before['fields']+before.get('auxiliary_fields',[])):
            raise SemanticMismatch('Sensitive form is outside the supported contract')
        # A transport/browser exception can happen after dispatching a write,
        # before an action result is recorded. Preserve the attempt separately
        # from operation success so the open-form path cannot blindly retry it.
        if before.get('root_role')=='' and target_owned and (
                command.action_name=='click' and meta.get('type')=='submit' or
                command.action_name=='press' and command.params.get('key')=='Enter' and binding['kind']=='field'):
            ctx['submission_attempted']=True
        result=execute(command)
        after=probe(page);extra=getattr(result,'extra',{}) or {}
        if after.get('open') and not ctx.get('owner'):ctx['owner']=after['component_id']
        valid=bool(result.success and (page_before==rt.page_id() or (before.get('open') and not after.get('open') and target_owned and (meta.get('type')=='submit' or (command.action_name=='press' and command.params.get('key')=='Enter' and binding['kind']=='field')) and urlsplit(ctx['start_url']).netloc==urlsplit(page.url).netloc)) and not extra.get('has_api_failure') and not after.get('ambiguous') and not after.get('errors')
            and (not (before.get('open') and after.get('open')) or before['component_id']==after['component_id']))
        if command.action_name=='fill':
            valid=bool(valid and binding['kind']=='field' and not next(f for f in before['fields'] if f['label']==binding['label'])['disabled']
                and target.input_value()==value and target.evaluate('e=>e.validity.valid'))
        elif command.action_name=='press':
            valid=bool(valid and binding['kind']=='field' and (command.params.get('key') in {'ControlOrMeta+A','Backspace'} or (command.params.get('key')=='Enter' and before.get('open') and (not after.get('open') or before.get('root_role')==''))))
        elif before.get('open') and before.get('root_role')=='' and target_owned and meta.get('type')=='submit':
            binding['kind']='submit'
        elif before.get('open') and not after.get('open'):
            binding['kind']='submit'
            valid=bool(valid and target_owned and meta.get('type')=='submit')
        elif not before.get('open') and after.get('open'):
            binding['kind']='open'
        elif before.get('open') and after.get('open'):
            valid=bool(valid and any(f['disabled'] for f in before['fields']) and all(not f['disabled'] for f in after['fields']))
        else:
            valid=False
        sensitive=any(f.get('sensitive') for f in before['fields']+after['fields']+before.get('auxiliary_fields',[])+after.get('auxiliary_fields',[]))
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
            application_failure=bool(extra.get('has_api_failure')),
            actual_target=meta,target_owned=target_owned,input_value=value if command.action_name=='fill' else None)
        ctx['actions'].append(record)
        return result

    def operation(self,task,callback,readback,replay=False,completion=None):
        rt=self.runtime
        self.context={'actions':[],'start_url':rt.driver.page.url};self.last_trace=None
        trace=dict(id=uuid.uuid4().hex,component_type='multi-step-form',actions=self.context['actions'],replay=replay)
        try:
            with NetworkEvidence(rt.driver.page) as network:
                callback()
            trace['network_evidence']=network.requests
        finally:
            trace['network_evidence']=network.requests
            if self.context.get('submission_attempted'):trace['submission_attempted']=True
            if (completion is None and trace['actions'] and
                    trace['actions'][0]['after'].get('root_role')=='' and
                    trace['actions'][-1]['after'].get('open') and is_submission(trace['actions'][-1])):
                completion={'form_state':'open-reset','context_url':self.context['start_url']}
            self.context=None
            try:trace['persistence']=readback()
            except Exception:trace['persistence']='uncertain'
            trace['independent_evidence']=getattr(readback,'evidence',[])
            if completion:
                trace['completion']=completion
                if completion.get('form_state')=='open-reset':
                    if rt.driver.page.url!=completion['context_url'] or not inline_completion(trace['actions'],completion):
                        trace['persistence']='uncertain'
                else:
                    resource_id=getattr(readback,'resource_id',None)
                    expected=completion['destination_template'].replace('{{resource_id}}',str(resource_id))
                    if resource_id:
                        try:rt.driver.page.wait_for_url(lambda u: urlsplit(u).path==expected,timeout=3000)
                        except Exception:pass
                    trace['navigation_verified']=bool(resource_id and urlsplit(rt.driver.page.url).path==expected)
                    if not trace['navigation_verified']:trace['persistence']='uncertain'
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
                and form_candidate_identity(p['steps'][0]['label'],p['steps'][-1]['label'])
                ==form_candidate_identity(identity['opener'],identity['submit'])),None)
        rebound=False
        if candidate:
            effective_completion=dict(candidate.get('completion') or {})
            context_binding=None
            def replay():
                nonlocal match,rebound,context_binding
                context_url=candidate.get('completion',{}).get('context_url')
                if context_url and page.url!=context_url:
                    binder=getattr(readback,'bind_context',None)
                    context_binding=binder(context_url,page.url) if binder else None
                    if not (context_binding and context_binding.get('status')=='verified' and
                            context_binding.get('source_url')==context_url and context_binding.get('target_url')==page.url):
                        raise SemanticMismatch('Observed page context changed')
                    effective_completion['context_url']=page.url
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
                        with source_reference(candidate, i):
                            self.dispatch(task,step['action'],button(page,step['label'],state.get('open',False),candidate.get('opener_features') if i==0 else None))
            try:trace=self.operation(task,replay,readback,True,effective_completion or None)
            except Exception as exc:error=exc;trace=self.last_trace or {}
            if context_binding:
                trace['context_binding']=context_binding
                rt.recorder.save(trace)
            success=trace.get('accepted',False)
            reason='postconditions-passed' if success else classify_failure(trace.get('actions',[]),None if isinstance(error,FormValidationError) else error).value
            attempted_submit=bool(trace.get('submission_attempted') or trace.get('actions') and is_submission(trace['actions'][-1]))
            if trace.get('persistence')=='uncertain' and attempted_submit:
                reason=Failure.UNCERTAIN.value
            self.last_outcome=dict(replayed=success,attempted=True,fallback=False,completed=success,
                failure=None if success else reason,dynamic_rebound=rebound,matching=match.evidence if match else {},
                trace_id=trace.get('id'),persistence=trace.get('persistence'))
            rt.repository.replay_result(candidate['id'],success,task,reason,context=scope,evidence=self.last_outcome)
            if boundary:boundary(success,self.last_outcome)
            if success or (attempted_submit and
                           (trace.get('persistence') in {'verified','uncertain'} or candidate['features']['root_role']=='')):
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
                for po in POGenerator.generate_many(trace, config=rt.config):
                    rt.repository.save(po)
            self.last_outcome.update(completed=completed,fallback_persistence=trace['persistence'])
            return completed
        except Exception as exc:
            self.last_outcome.update(completed=False,fallback_error=type(exc).__name__)
            return False


class FormObservationAnalyzer:
    """Normalize actual browser observations into existing form trace contracts.

    This adapter consumes evidence, never chooses actions. Caller supplies an
    independent operation oracle; browser API success and dialog closure alone
    cannot qualify a trace. An unrelated action invalidates a pending window.
    """
    @staticmethod
    def traces(observations, verify):
        pending=[]; output=[]
        for observation in observations:
            a=dict(observation)
            before=a.get('before') or {};after=a.get('after') or {}
            if a.get('action') not in {'click','fill','press'}:
                pending=[];continue
            if not before.get('open') and after.get('open') and a['action']=='click':
                pending=[]
                if not (a.get('actual_target') or {}).get('name'):continue
                a['binding']={'kind':'open','label':a['actual_target']['name']}
                a['component_id']=after.get('component_id')
            elif pending and before.get('open'):
                owner=pending[0]['component_id']
                target=a.get('actual_target') or {}
                if before.get('component_id')!=owner or target.get('form_id')!=owner:
                    pending=[];continue
                a['component_id']=owner
                if a['action']=='fill' or (a['action']=='press' and a.get('key')=='Enter' and (not after.get('open') or before.get('root_role')=='')):
                    fields=before.get('fields',[])
                    matches=[(i,f) for i,f in enumerate(fields) if f['selector']==target.get('field_selector')]
                    if len(matches)!=1:pending=[];continue
                    i,f=matches[0]
                    a['binding']=dict(kind='field',label=f['label'],parameter='field_'+str(i))
                    if a['action']=='fill':a['parameters']={'value':'{{field_'+str(i)+'}}'}
                elif a['action']=='click' and target.get('type')=='submit':
                    a['binding']={'kind':'submit','label':target['name']}
                else:
                    pending=[];continue
            else:
                pending=[];continue
            a.setdefault('parameters',{})
            a['sensitive']=any(f.get('sensitive') for f in before.get('fields',[])+after.get('fields',[])+before.get('auxiliary_fields',[])+after.get('auxiliary_fields',[]))
            a['validated']=bool(a.get('execution_success') and not a['sensitive'] and not before.get('errors') and not before.get('ambiguous') and not after.get('errors') and not after.get('ambiguous') and (not after.get('open') or after.get('component_id')==a['component_id']))
            if a['action']=='fill':
                after_fields=[item for item in after.get('fields',[]) if item['label']==f['label']]
                a['validated']=bool(a['validated'] and a.get('value_matches') and len(after_fields)==1 and after_fields[0].get('valid') and not f.get('disabled') and not f.get('readonly'))
            # Browser-level source goals are preserved; operation task continuity
            # comes from an explicit enclosing exploration task, never label text.
            if pending and a['task_id']!=pending[0]['task_id']:
                pending=[];continue
            a['sequence']=len(pending)+1
            pending.append(a)
            if is_submission(a):
                trace=dict(id=uuid.uuid4().hex,component_type='multi-step-form',actions=pending,
                           semantic_operation='owned-form-submit',source='observed-browser-actions')
                try:
                    evidence=verify(trace)
                except Exception as exc:
                    evidence={'status':'uncertain','error':type(exc).__name__}
                trace['independent_evidence']=evidence
                trace['persistence']=evidence.get('status','uncertain')
                if after.get('open') and before.get('root_role')=='':
                    context_url=pending[0].get('page_url_before')
                    if context_url and all(x.get('page_url_after')==context_url for x in pending):
                        trace['completion']={'form_state':'open-reset','context_url':context_url}
                if evidence.get('completion'):
                    trace['completion']=evidence['completion']
                    trace['navigation_verified']=bool(evidence.get('status')=='verified')
                trace['accepted']=FormAnalyzer.qualifies(trace)
                output.append(trace);pending=[]
        return output
