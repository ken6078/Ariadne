"""Opt-in learning from ordinary driver commands, without task result adapters.

Learns only flat JSON creation flows with an observed independent collection read.
Unknown/sensitive operations abstain. Replay always requires a caller's permit.
"""
import copy
import os
import uuid
from pathlib import Path

from agent_framework import ActionCommand, ActionResult
from core.observed_readback import ObservedNetwork, origin
from core.workflow_objects import ACTIONS, KEYS, digest, target_contract


IDENTITY = '''e=>[e.tagName.toLowerCase(),e.type||'',e.name||'',
 e.getAttribute('aria-label')||e.title||(e.labels?.length===1?e.labels[0].textContent:'')||e.placeholder||
 (e.tagName==='BUTTON'?(e.innerText||''):''),typeof e.className==='string'?e.className:'']'''


def descriptor(locator):
    contract=target_contract(locator)
    if contract['sensitive']: raise ValueError('sensitive-target')
    return dict(contract=contract,identity=digest(locator.evaluate(IDENTITY)))


def resolve(page,binding):
    candidates=page.locator('input:visible,textarea:visible,select:visible,button:visible,a:visible,[role="button"]:visible,[role="option"]:visible,[role="gridcell"]:visible')
    matches=[]
    for candidate in candidates.all():
        try:
            if descriptor(candidate)==binding: matches.append(candidate)
        except Exception: continue
    if len(matches)!=1: raise ValueError('missing-or-ambiguous-observed-target')
    return matches[0]


class AutomaticReadback:
    def __init__(self,network,contract,parameters):
        self.network=network;self.contract=contract;self.parameters=parameters
        self.fact=contract['fact']
        self.facts={'baseline_available':'precondition',self.fact:'business'}
        self.receipt=None

    def before(self):
        snapshot=getattr(self,'frozen_baseline',None)
        self.baseline=[r for r in (snapshot if snapshot is not None else self.network.snapshot(refresh=True)) if r.collection==self.contract['collection'] and list(r.path)==self.contract['record_path']]
        self.since=getattr(self,'frozen_since',self.network.sequence)
        return {'baseline_available':len(self.baseline)==1,self.fact:False}

    def after(self):
        self.network.wait_for_write(self.since)
        proof,reason=self.network.creation(self.baseline,self.since,self.parameters,self.contract)
        self.receipt=proof['receipt'] if proof else {'reason':reason}
        return {'baseline_available':len(self.baseline)==1,self.fact:proof is not None}


class AutomaticWorkflowRuntime:
    def __init__(self,owner):
        self.owner=owner
        self.driver=owner.driver
        self.network=None
        self.page=None
        self.pending=None
        self.last_report={}
        self._processing=False
        self.batch_active=False
        self.capture_depth=0

    def attach(self,page):
        if page is not self.page:
            self.page=page
            self.network=ObservedNetwork(page)
            self.pending=None
        page._automatic_workflow_runtime=self
        from core.workflow_capture import install
        install()

    def capture_suspended(self):
        current=getattr(self.driver, 'page_objects', None)
        return (self.capture_depth or self._processing or getattr(current, "workflow", None) is not self.owner.workflow
                or self.owner.workflow.scope is not None
                or getattr(current, '_replaying', False)
                or any(getattr(getattr(current, name, None), 'context', None) is not None
                       for name in ('form', 'dropdown', 'date_picker')))

    def capture_evaluation(self, execute):
        # Implemented by the DOM journal; a read-only evaluation adds no action.
        from core.workflow_journal import capture
        return capture(self, execute)

    def _new_scope(self,goal):
        self.network.drain()
        return dict(goal=digest(str(goal)),values={},bindings={},baseline=self.network.snapshot(refresh=True),
            since=self.network.sequence,index=dict(id=uuid.uuid4().hex,aut=digest(origin(self.page.url)),
                actions=[],targets={},parameters={},evidence=[]))

    def abandon(self,reason):
        scope,self.pending=self.pending,None
        if scope and scope['index']['actions']:
            try:
                self.owner.recorder.save(scope['index'])
                from core.page_objects import _write
                _write(Path(self.owner.config.directory)/'automatic'/(scope['index']['id']+'.json'),
                    dict(status='abstained',reason=reason,generated_ids=[],source_trace_id=scope['index']['id'],
                         evidence_reason=scope.get('evidence_reason'),evidence_diagnostics=getattr(self.network,'diagnostics',{}),
                         actions=len(scope['index']['actions'])))
            except Exception:
                # Observation/storage failure must not retry or block a browser action.
                pass
        self.last_report={'status':'abstained','reason':reason,'generated_ids':[]}

    def form_ids(self):
        # Many real applications render popovers without a form/dialog role.
        # Infer a local interaction group from actual editable controls and an
        # actionable button, never from framework classes or business labels.
        return set(self.page.evaluate(r'''prefix => {
          const visible=e=>!!(e.getClientRects().length);
          const roots=new Set([...document.querySelectorAll('form,[role=dialog],[aria-modal=true]')].filter(visible));
          for(const e of document.querySelectorAll('input,textarea,select')) {
            if(!visible(e))continue;
            let root=e.closest('form,[role=dialog],[aria-modal=true]');
            if(!root) {
              for(let p=e.parentElement;p && p!==document.body;p=p.parentElement) {
                if([...p.querySelectorAll('button,[role=button],input[type=submit]')].some(visible)){root=p;break;}
              }
            }
            if(root)roots.add(root);
          }
          return [...roots].map(e=>{
            if(!e.hasAttribute('data-auto-scope'))e.setAttribute('data-auto-scope',prefix+'-'+Math.random().toString(36).slice(2));
            return e.getAttribute('data-auto-scope');
          });
        }''',uuid.uuid4().hex))

    def prepare(self,command,locator=None):
        self.attach(self.driver.page)
        if self.pending and self.pending['index']['aut']!=digest(origin(self.page.url)):
            self.abandon('origin-boundary')
        action=command.action_name.lower()
        params=command.params
        tracked=None
        try:
            if action not in ACTIONS or (action=='press' and params.get('key') not in KEYS):
                self.abandon('unsupported-action-boundary')
            else:
                locator=locator if locator is not None else self.page.locator(str(params.get('selector') or params.get('target') or '')).first
                # Observe after the control is mounted, as Playwright's own
                # actionability wait would do, before taking its source contract.
                locator.wait_for(state='visible',timeout=self.driver.timeout_ms)
                before_forms=self.form_ids()
                if self.pending and self.pending.pop('navigation_pending',False):
                    owner=locator.evaluate('(e)=>e.closest("[data-auto-scope]")?.getAttribute("data-auto-scope")||null')
                    opened=before_forms-self.pending.get('before_forms',set())
                    if owner and owner in opened:
                        self.pending['form_owner']=owner
                        self.pending['opened_groups']=opened
                    else:
                        self.abandon('navigation-boundary')
                if self.pending and command.goal_id!='browser-observed' and self.pending['goal']!=digest(str(command.goal_id)):
                    owner=locator.evaluate('(e)=>e.closest("[data-auto-scope]")?.getAttribute("data-auto-scope")||null')
                    if owner and owner in self.pending.get('opened_groups',set()):
                        self.pending['form_owner']=owner
                    elif not owner or owner!=self.pending.get('form_owner'):
                        self.abandon('task-boundary')
                binding=descriptor(locator)
                if self.pending is None: self.pending=self._new_scope(command.goal_id)
                scope=self.pending
                scope['before_forms']=before_forms
                scope['last_action_url']=self.page.url
                if len(scope['index']['actions'])>=128: raise ValueError('scope-limit')
                ref=next((r for r,b in scope['bindings'].items() if b==binding),None)
                if ref is None:
                    ref='t'+str(len(scope['bindings']))
                    scope['bindings'][ref]=binding
                    scope['index']['targets'][ref]=binding['contract']
                tracked=dict(id='a'+str(len(scope['index']['actions'])),action=action,target_ref=ref,execution_success=False)
                if action in {'fill','select_option'}:
                    parameter='p'+str(len(scope['values']))
                    value=params.get('value',params.get('text',''))
                    if not isinstance(value,str) or len(value)>2048: raise ValueError('unsupported-input')
                    scope['values'][parameter]=value
                    scope['index']['parameters'][parameter]={'secret':False}
                    tracked['parameter_ref']=parameter
                if action=='press': tracked['key']=params['key']
                scope['index']['actions'].append(tracked)
        except Exception:
            self.abandon('unsafe-or-unresolved-target')
            tracked=None
        return tracked

    def completed(self,tracked,command,result,locator=None):
        if tracked is None or self.pending is None: return
        matched=True
        if result.success and command.action_name in {'fill','select_option'}:
            try:
                params=command.params
                locator=locator if locator is not None else self.page.locator(str(params.get('selector') or params.get('target') or '')).first
                matched=locator.input_value()==params.get('value',params.get('text',''))
            except Exception: matched=False
        extra=getattr(result,'extra',{}) or {}
        tracked['execution_success']=bool(result.success and matched and not extra.get('has_api_failure'))
        if not tracked['execution_success']:
            self.abandon('execution-failed')
            return
        opened_context=False
        try:
            current=self.form_ids()
            new=current-self.pending.get('before_forms',set())
            self.pending['opened_groups']=new or self.pending.get('opened_groups',set())
            opened_context=False
            if new:
                semantic=set(self.page.locator('form:visible,[role="dialog"]:visible,[aria-modal="true"]:visible').evaluate_all(
                    '(es)=>es.map(e=>e.getAttribute("data-auto-scope"))'))
                focused=self.page.evaluate('()=>document.activeElement?.closest("[data-auto-scope]")?.getAttribute("data-auto-scope")||null')
                opened_context=bool(new & semantic or focused in new)
            if len(new)==1:
                self.pending['form_owner']=next(iter(new))
            elif self.pending.get('form_owner') is None:
                params=command.params
                locator=locator if locator is not None else self.page.locator(str(params.get('selector') or params.get('target') or '')).first
                token=locator.evaluate('(e)=>e.closest("[data-auto-scope]")?.getAttribute("data-auto-scope")||null')
                if token: self.pending['form_owner']=token
        except Exception: pass
        if not self.batch_active:
            if self.pending['values'] and (command.action_name=='click' or
                    (command.action_name=='press' and command.params.get('key')=='Enter')):
                self.network.wait_for_write(self.pending['since'])
            self.flush()
            if self.pending and not opened_context and self.page.url!=self.pending.get('last_action_url',self.page.url):
                if self.pending['values']:
                    self.abandon('navigation-boundary')
                else:
                    # React may mount the opened popup after click returns.
                    # Resolve the boundary against the next actual target.
                    self.pending['navigation_pending']=True

    def execute_inner(self,command,execute):
        tracked=self.prepare(command)
        try:
            execute()
        except Exception:
            self.completed(tracked,command,ActionResult(success=False,observation='inner-action-failed'))
            raise
        self.completed(tracked,command,ActionResult(success=True,observation='inner-action-completed'))

    def execute(self,command,execute,locator=None):
        self.capture_depth+=1
        try:
            return self._execute(command,execute,locator)
        finally:
            self.capture_depth-=1

    def _execute(self,command,execute,locator=None):
        """Record an authorized action once; batches report actual inner operations."""
        if command.action_name.lower()=='fill_many':
            self.attach(self.driver.page)
            self.batch_active=True
            try:
                result=execute(command)
            finally: self.batch_active=False
            if not result.success or (getattr(result,'extra',{}) or {}).get('has_api_failure'): self.abandon('batch-execution-failed')
            else: self.flush()
            return result
        reused=self.try_planned_reuse(command,locator)
        if reused is not None: return reused
        # Finish asynchronous evidence before opening another action scope.
        self.flush()
        tracked=self.prepare(command,locator)
        # Never retry an exception from the original executor.
        try:
            result=execute(command)
        except Exception:
            self.completed(tracked,command,ActionResult(success=False,observation='browser-action-failed'),locator)
            raise
        self.completed(tracked,command,result,locator)
        return result

    def flush(self):
        if self._processing or not self.pending or not self.network: return
        self._processing=True
        try:
            scope=self.pending
            self.network.drain()
            if self.network.sequence>scope['since'] and scope['values']:
                attempts=scope.setdefault('verification_attempts',{})
                count=attempts.get(self.network.sequence,0)
                if count>=3:
                    self.abandon('readback-attempt-limit')
                    return
                attempts[self.network.sequence]=count+1
            proof,reason=self.network.creation(scope['baseline'],scope['since'],scope['values'])
            if proof is None:
                scope['evidence_reason']=reason
                self.last_report=dict(status='waiting-for-independent-evidence',reason=reason,generated_ids=[])
                return
            index=scope['index']
            ids=[a['id'] for a in index['actions']]
            if not ids: return
            index['evidence']=[dict(id='e0',adapter='automatic',fact='baseline_available',kind='precondition',phase='before',
                action_ref=ids[0],covers=[],value=True),dict(id='e1',adapter='automatic',fact=proof['fact'],kind='business',phase='after',
                action_ref=ids[-1],covers=ids,value=True)]
            from core.page_objects import POGenerator
            self.owner.recorder.save(index)
            definitions=POGenerator.generate_many({'workflow_index':index},config=self.owner.config,
                backend_generator=self.owner.workflow.generator)
            for po in definitions:
                self.owner.repository.save(po)
                entry=self.owner.repository.entries[po['id']]
                learned_contract=dict(version='observed-create/1',
                    bindings=copy.deepcopy(scope['bindings']),collection=proof['collection'],record_path=proof['record_path'],
                    parameter_fields=proof['parameter_fields'],fact=proof['fact'])
                previous=entry.get('automatic_contract')
                if previous is not None and previous!=learned_contract:
                    # A newly observed binding is not a verified replay binding.
                    entry.setdefault('binding_revalidations',[]).append(dict(reason='observed-binding-changed',
                        source_trace_id=index['id'],previous_digest=digest(previous),new_digest=digest(learned_contract)))
                    entry['definition']=po
                entry['automatic_contract']=learned_contract
            if definitions: self.owner.repository.flush()
            self.last_report=dict(status='generated' if definitions else ('generation-disabled' if not self.owner.config.generate else 'model-abstained'),
                generated_ids=[p['id'] for p in definitions],source_trace_id=index['id'],receipt=proof['receipt'],
                evidence_origin='observed-network-and-independent-read',configured_business_adapter=False,
                model_report=dict(self.owner.workflow.generator.report))
            from core.page_objects import _write
            _write(Path(self.owner.config.directory)/'automatic'/ (index['id']+'.json'),self.last_report)
            self.pending=None
        except Exception:
            self.abandon('evidence-or-generation-failed')
        finally: self._processing=False

    def try_planned_reuse(self,command,locator=None):
        """Replace only the final action of an already selected matching plan.

        No invented navigation/input and no fallback after an uncertain write.
        Permission is explicit and origin-bound; ordinary capture needs no permit.
        """
        from core.workflow_objects import ReplayPermit
        allowed=os.getenv('PO_AUTO_REPLAY_ORIGIN','')
        if (not self.owner.config.reuse or not self.pending or allowed!=origin(self.page.url)
                or command.action_name not in {'click','press'}): return None
        permit=ReplayPermit(digest(allowed),isolated=os.getenv('PO_AUTO_REPLAY_ISOLATED','0')=='1',
                            authorized_task=os.getenv('PO_AUTO_REPLAY_AUTHORIZED','0')=='1')
        try: permit.check(digest(origin(self.page.url)))
        except ValueError: return None
        scope=self.pending
        if not scope['values']: return None
        try:
            target=locator if locator is not None else self.page.locator(str(command.params.get('selector') or command.params.get('target') or '')).first
            binding=descriptor(target)
        except Exception: return None
        candidates=[]
        for po_id,entry in self.owner.repository.entries.items():
            po=entry['definition'];contract=entry.get('automatic_contract')
            if not contract or entry.get('unreliable') or po['lifecycle']['status']=='proposed': continue
            if po['source_index']['aut']!=scope['index']['aut']: continue
            source=po['source_index']['actions'];prefix=scope['index']['actions']
            if len(source)!=len(prefix)+1 or source[:-1]!=prefix: continue
            if any(contract['bindings'].get(ref)!=b for ref,b in scope['bindings'].items()): continue
            final=source[-1]
            if final['action']!=command.action_name or contract['bindings'][final['target_ref']]!=binding: continue
            if final.get('key')!=command.params.get('key'): continue
            if set(scope['values'])!=set(contract['parameter_fields']): continue
            candidates.append((po_id,entry))
        if len(candidates)!=1: return None
        po_id,entry=candidates[0];contract=entry['automatic_contract']
        adapter=AutomaticReadback(self.network,contract,scope['values'])
        # Preserve the actual pre-action snapshot and mutation boundary.
        adapter.frozen_baseline=scope['baseline'];adapter.frozen_since=scope['since']
        bindings={ref:(lambda b=b:resolve(self.page,b)) for ref,b in contract['bindings'].items()}
        # Completed prefix controls may be gone. They are never resolved again.
        self.pending=None
        success=self.owner.workflow.replay(entry['definition'],bindings=bindings,parameters=scope['values'],
            adapters={'automatic':adapter},aut=origin(self.page.url),permit=permit,
            _observed_prefix=scope['index']['actions'])
        self.last_report=dict(self.owner.workflow.last_report,selection='ordinary-planner-observed-prefix',
            po_id=po_id,receipt=adapter.receipt,configured_business_adapter=False,
            evidence_origin='observed-network-and-independent-read')
        from core.page_objects import _write
        _write(Path(self.owner.config.directory)/'automatic'/(self.last_report['source_trace_id']+'.json'),self.last_report)
        return ActionResult(success=success,observation='workflow-planned-completion',extra={'workflow':dict(self.last_report)})

    def replay(self,po_id,parameters,permit):
        """Rebind live controls and discovered reads; no AUT-specific task adapter."""
        self.attach(self.driver.page)
        entry=self.owner.repository.entries[po_id]
        contract=entry.get('automatic_contract')
        if not contract or contract.get('version')!='observed-create/1': raise ValueError('missing-automatic-contract')
        self.abandon('controlled-replay-boundary')
        bindings={ref:(lambda b=b:resolve(self.page,b)) for ref,b in contract['bindings'].items()}
        adapter=AutomaticReadback(self.network,contract,parameters)
        success=self.owner.workflow.replay(entry['definition'],bindings=bindings,parameters=parameters,
            adapters={'automatic':adapter},aut=origin(self.page.url),permit=permit)
        self.last_report=dict(self.owner.workflow.last_report,configured_business_adapter=False,
                              evidence_origin='observed-network-and-independent-read',receipt=adapter.receipt)
        return success


def create_automatic(owner):
    enabled=os.getenv('PO_AUTO_WORKFLOW_ENABLED','0').lower() in {'1','true','yes','on'}
    if enabled and owner.config.generator_mode == 'llm':
        return AutomaticWorkflowRuntime(owner)
    return None
