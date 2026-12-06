"""Paired real-Chromium component experiment with independent SQLite oracle.

Reuses the previous fault framework's DOM mutation and click rejection approach.
The deterministic local AUT exposes a committed acknowledgement contract; the
optimistic fault omits that evidence and does not write the database.
"""
import argparse
import copy
import hashlib
import json
import random
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from agent_framework import ActionCommand
from core.component_memory import ComponentInteractionMemory, build_component_signature
from core.dropdown_objects import observe_dropdowns, PROBE
from core.page_objects import PageObjectRuntime, POConfig
from experiments.context_po.baseline.page_objects import PageObjectRuntime as StrictRuntime
from experiments.dropdown_failures.worker import MUTATE
from experiments.po_reuse.evaluate import write
from infrastructure.browser_drivers import PlaywrightDriver
from playwright.sync_api import Locator, Page

SCENARIOS = ['control', 'dom_structure', 'selector_change', 'equivalent_role_name',
             'missing_option', 'action_failure', 'partial_execution',
             'postcondition_failure', 'persistence_failure']
HTML = '''<!doctype html><html><body><section id="component"><div id="trigger"><div title="Todo">Todo</div><svg><title>Move Card To List</title></svg></div></section><script>
window.pending=0;
const root=document.querySelector('section'),trigger=document.querySelector('#trigger');
trigger.onclick=()=>{
 trigger.hidden=true;
 const owner=document.createElement('div');owner.setAttribute('aria-expanded','true');owner.setAttribute('aria-controls','portal');root.append(owner);
 const menu=document.createElement('div');menu.id='portal';menu.setAttribute('role','dialog');
 for(const value of ['Todo','Done','Review']){
  const option=document.createElement('div');option.setAttribute('name',value);option.setAttribute('role','option');option.textContent=value;
  option.onclick=()=>{
   menu.remove();owner.remove();trigger.hidden=false;trigger.querySelector('[title]').setAttribute('title',value);trigger.querySelector('[title]').textContent=value;
   window.pending++;
   fetch('/selection',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({value})}).then(r=>r.json()).finally(()=>window.pending--);
  };menu.append(option);
 }document.body.append(menu);
};
</script></body></html>'''


class AUT:
    def __init__(self, directory):
        self.database = directory/'oracle.sqlite'
        with sqlite3.connect(self.database) as db:
            db.execute('CREATE TABLE selection (value TEXT)')
            db.execute("INSERT INTO selection VALUES ('Todo')")
        self.scenario = 'control'
        self.responses = []
        aut = self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_GET(self):
                payload = HTML.encode()
                self.send_response(200); self.send_header('Content-Type','text/html'); self.end_headers(); self.wfile.write(payload)
            def do_POST(self):
                value = json.loads(self.rfile.read(int(self.headers['Content-Length'])))['value']
                if aut.scenario != 'persistence_failure':
                    with sqlite3.connect(aut.database) as db:
                        db.execute('UPDATE selection SET value=?', (value,))
                    result = dict(success=True, committed=True, value=value)
                else:
                    result = dict(success=True)  # optimistic UI and 200; no commit
                aut.responses.append(result)
                self.send_response(200); self.send_header('Content-Type','application/json')
                if result.get('committed'):
                    self.send_header('X-Commit-Ack', value)
                self.end_headers(); self.wfile.write(json.dumps(result).encode())
        self.server = ThreadingHTTPServer(('127.0.0.1',0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = 'http://127.0.0.1:'+str(self.server.server_port)

    def reset(self, scenario):
        self.scenario = scenario
        self.responses.clear()
        with sqlite3.connect(self.database) as db:
            db.execute("UPDATE selection SET value='Todo'")

    def oracle(self):
        with sqlite3.connect(self.database) as db:
            return db.execute('SELECT value FROM selection').fetchone()[0]


def run(output, trials=10, seed=20261204):
    from experiments.context_po.source_integrity import verify_sources
    integrity = verify_sources()
    output.mkdir(parents=True, exist_ok=False)
    aut = AUT(output)
    rng = random.Random(seed)
    rows, order = [], []
    manifest = dict(seed=seed, trials=trials, scenarios=SCENARIOS, order=order,
                    source_integrity=integrity,
                    application='local component AUT with SQLite persistence',
                    baseline='frozen pre-change runtime; unchanged memory executor',
                    source_hashes={str(p):hashlib.sha256(p.read_bytes()).hexdigest()
                        for p in [Path(__file__), Path('experiments/context_po/analyze.py'),
                                  Path('experiments/context_po/source_integrity.py'),
                                  Path('experiments/context_po/source_integrity.json'),
                                  Path('core/form_objects.py'),Path('core/semantic_identity.py'),
                                  Path('core/po_runtime.py'),*Path('experiments/context_po/baseline').glob('*.py'),
                                  Path('core/po_context.py'),Path('core/dropdown_objects.py'),Path('core/page_objects.py'),
                                  Path('core/date_picker_objects.py'),Path('strategies/dropdown_tasks.py'),
                                  Path('core/component_memory.py'),Path('infrastructure/browser_drivers.py'),
                                  Path('experiments/dropdown_failures/worker.py'),Path('resources/page_objects/po.schema.json')]})
    write(output/'manifest.json',manifest)
    driver = PlaywrightDriver(headless=True, timeout_ms=350)
    driver._wait_networkidle = lambda *a, **k: driver.page.wait_for_function('window.pending===0', timeout=3000)
    original_execute = driver.execute
    original_click, original_page_click, original_js = Locator.click, Page.click, Page.eval_on_selector
    signature = build_component_signature(field_type='dropdown', semantic_role='UNKNOWN',label_text='Move Card To List')
    state = dict(active=False, scenario='control', faults=[])
    acks = []
    def response(resp):
        if resp.request.method == 'POST' and resp.url.endswith('/selection'):
            acks.append(dict(status=resp.status, committed_value=resp.headers.get('x-commit-ack')))
    driver.page.on('response', response)
    def persistence(actions):
        # Only network response bodies; never reads AUT state or SQLite.
        if not acks:
            return 'uncertain'
        ack = acks[-1]
        return 'verified' if ack.get('status')==200 and ack.get('committed_value')=='Done' else 'uncertain'
    driver.po_persistence_evidence = persistence

    def inject(original, target, *args, **kw):
        if state['active'] and state['scenario'] in {'action_failure','partial_execution'}:
            option = target.get_attribute('name',timeout=100) if target.count()==1 else None
            if state['scenario']=='action_failure' or option=='Done':
                state['faults'].append(dict(kind='click_rejected',option=option))
                raise RuntimeError('Controlled browser failure')
        return original(target,*args,**kw)
    def loc_click(target,*args,**kw):
        return inject(original_click,target,*args,**kw)
    def page_click(page,selector,*args,**kw):
        if state['active']:
            inject(lambda *a,**k:None,page.locator(selector))
        return original_page_click(page,selector,*args,**kw)
    def js(page,selector,expression,*args,**kw):
        if 'e.click()' in expression:
            inject(lambda *a,**k:None,page.locator(selector))
        return original_js(page,selector,expression,*args,**kw)

    learned_steps = []
    def explore(component, runtime):
        probe = driver.page.locator(component['selector']).evaluate(PROBE,'Done')
        for kind in (['option'] if probe['open'] else [] if probe['selected_matches'] else ['anchor','option']):
            target = runtime.dropdown.bind(component,kind,'Done')
            if kind == 'anchor':
                learned_step = {'op': 'click_anchor'}
            else:
                menu = target.locator('..')
                observed_selector = menu.evaluate('e=>e.tagName.toLowerCase()')+'[role='+json.dumps(menu.get_attribute('role'))+'] > [name="{value}"]'
                learned_step = {'op': 'click', 'sel': observed_selector}
            target.evaluate('(e)=>e.setAttribute("data-explore","yes")')
            try:
                result = driver.execute(ActionCommand('task','click',{'selector':'[data-explore="yes"]'}))
                if not result.success:
                    break
                learned_steps.append(learned_step)
            finally:
                driver.page.locator('[data-explore]').evaluate_all('(es)=>es.forEach(e=>e.removeAttribute("data-explore"))')

    try:
        with patch.object(Locator,'click',loc_click), patch.object(Page,'click',page_click), patch.object(Page,'eval_on_selector',js):
            # Learn once per paired trial; every group receives byte-identical PO,
            # source trace, memory steps and initial database state.
            for trial in range(trials):
                learned_dir = output/'learned'/str(trial)
                learned_steps.clear()
                aut.reset('control'); acks.clear(); driver.page.goto(aut.url)
                learned = StrictRuntime(driver, POConfig(True,True,False,str(learned_dir)))
                driver.page_objects = learned
                component = observe_dropdowns(driver.page)[0]
                assert learned.dropdown.select_option(component,'Done','task',lambda:explore(component,learned))
                assert aut.oracle()=='Done'
                definitions = copy.deepcopy(learned.repository.entries)
                steps = copy.deepcopy(learned_steps)
                assert len(steps) == 2
                write(learned_dir/'memory-plan.json',steps)
                for scenario in rng.sample(SCENARIOS,len(SCENARIOS)):
                    groups = rng.sample(list('ABC'),3)
                    order.append(dict(trial=trial,scenario=scenario,groups=groups))
                    for group in groups:
                        directory=output/scenario/f'trial-{trial}'/group; directory.mkdir(parents=True)
                        aut.reset(scenario); acks.clear(); driver.page.goto(aut.url)
                        driver.page.context.tracing.start(screenshots=False, snapshots=True, sources=False)
                        state.update(active=False,scenario=scenario,faults=[])
                        cls = PageObjectRuntime if group=='C' else StrictRuntime
                        runtime = cls(driver,POConfig(True,False,True,str(directory/'po')))
                        runtime.repository.entries=copy.deepcopy(definitions);runtime.repository.flush()
                        driver.page_objects = None if group=='A' else runtime
                        memory=ComponentInteractionMemory();memory.remember_success(signature,'step_plan',steps=copy.deepcopy(steps))
                        mapped = 'selector_change' if scenario=='equivalent_role_name' else scenario
                        if scenario=='selector_change':
                            driver.page.evaluate('''() => {window.__fault={changes:[],active:true};new MutationObserver(()=>{
                              for(const e of document.querySelectorAll('[role="option"][name]')){
                                e.setAttribute('aria-label',e.getAttribute('name'));e.removeAttribute('name');window.__fault.changes.push('name-to-aria-label');}
                            }).observe(document.body,{childList:true,subtree:true});}''')
                        else:
                            driver.page.evaluate(MUTATE,mapped)
                        if scenario == 'equivalent_role_name':
                            driver.page.locator('svg > title').evaluate("e=>e.textContent='MOVE CARD TO LIST!'")
                        component=observe_dropdowns(driver.page)[0]
                        write(directory/'initial.json',dict(database=aut.oracle(),component=component))
                        (directory/'before.html').write_text(driver.page.content())
                        state['active']=True; primary={}; fallback=[False]
                        def boundary(reported,error=None):
                            primary.update(reported=bool(reported),database=aut.oracle(),
                                probe=driver.page.locator(component['selector']).evaluate(PROBE,'Done'),
                                responses=list(acks),fault=driver.page.evaluate('window.__fault'),
                                rejected_clicks=list(state['faults']),error=error)
                            state['active']=False
                            driver.page.evaluate('window.__fault.active=false')
                        original_operation=runtime.dropdown.operation
                        def operation(c,v,t,callback,replay=False):
                            if not replay:
                                if not primary:
                                    boundary(False,'lookup-declined')
                                fallback[0]=True
                                return original_operation(c,v,t,callback,replay)
                            try:
                                trace=original_operation(c,v,t,callback,replay)
                            except Exception as exc:
                                boundary(False,type(exc).__name__);raise
                            # Runtime persistence gate executes after operation returns.
                            boundary(trace['accepted'])
                            return trace
                        runtime.dropdown.operation=operation
                        tick=time.perf_counter();error=None
                        try:
                            if group=='A':
                                result=driver.execute_interaction_steps(component['trigger_selector'],'Done',memory.suggest(signature).steps)
                                extra=result.extra or {}; probe=driver.page.locator(component['selector']).evaluate(PROBE,'Done')
                                success=bool(result.success and not extra.get('step_errors') and not extra.get('has_api_failure') and probe['selected_matches'] and not probe['open'] and not probe['errors'])
                                boundary(success)
                                if not success:
                                    fallback[0]=True;explore(component,runtime)
                                completed=driver.page.locator(component['selector']).evaluate(PROBE,'Done')['selected_matches']
                                outcome={}
                            else:
                                completed=runtime.dropdown.select_option(component,'Done','task',lambda:explore(component,runtime))
                                outcome=runtime.dropdown.last_outcome
                                if primary and runtime.repository.entries:
                                    history=next(iter(runtime.repository.entries.values()))['reuse_history']
                                    if history: primary['reported']=history[-1]['success']
                        except Exception as exc:
                            error=type(exc).__name__;completed=False;outcome=runtime.dropdown.last_outcome or {}
                            if not primary:boundary(False,error)
                        elapsed=time.perf_counter()-tick
                        driver.page.context.tracing.stop(path=str(directory/'browser-trace.zip'))
                        if group!='A':
                            history=next(iter(runtime.repository.entries.values()))['reuse_history']
                            if history:primary['reported']=history[-1]['success']
                        valid=scenario in {'control','dom_structure','selector_change','equivalent_role_name'}
                        correct=primary['reported'] and primary['database']=='Done'
                        entry=next(iter(runtime.repository.entries.values()))
                        row=dict(trial=trial,scenario=scenario,group=group,primary=primary,outcome=outcome,error=error,
                            reuse_success=correct,false_acceptance=primary['reported'] and primary['database']!='Done',
                            false_rejection=valid and not correct,detected_failure=not valid and not primary['reported'],
                            fallback=fallback[0],fallback_recovered=fallback[0] and bool(completed) and aut.oracle()=='Done',
                            quarantined=entry['unreliable'],scoped_exclusions=sum(b.get('retry_after',0)>time.time() for b in entry.get('bindings',{}).values()),
                            task_complete=bool(completed) and aut.oracle()=='Done',database_final=aut.oracle(),
                            reported_completed=bool(completed),seconds=elapsed,
                            rebinding_candidate=scenario in {'selector_change','equivalent_role_name'},
                            learned_sha256=hashlib.sha256(json.dumps(definitions,sort_keys=True).encode()).hexdigest())
                        write(directory/'run.json',row);write(directory/'repository.json',runtime.repository.entries)
                        rows.append(row);write(output/'runs.json',rows)
                        print(json.dumps({k:row[k] for k in ['trial','scenario','group','reuse_success','task_complete','false_acceptance']}),flush=True)
    finally:
        driver.close();aut.server.shutdown();aut.server.server_close()
        manifest['completed_runs']=len(rows)
        manifest['status']='completed' if len(rows)==trials*len(SCENARIOS)*3 else 'incomplete'
        manifest['sources_unchanged']=all(hashlib.sha256(Path(p).read_bytes()).hexdigest()==h for p,h in manifest['source_hashes'].items())
        write(output/'manifest.json',manifest)
    summary=[]
    for scenario in SCENARIOS:
        for group in 'ABC':
            subset=[r for r in rows if r['scenario']==scenario and r['group']==group]
            summary.append(dict(scenario=scenario,group=group,n=len(subset),
                **{key:sum(bool(r[key]) for r in subset) for key in ['reuse_success','detected_failure','false_acceptance','false_rejection','fallback','fallback_recovered','quarantined','task_complete']},
                mean_seconds=sum(r['seconds'] for r in subset)/len(subset)))
    write(output/'summary.json',summary)
    assert len(rows)==trials*len(SCENARIOS)*3
    assert all(len({r['learned_sha256'] for r in rows if r['trial']==t})==1 for t in range(trials))
    return rows


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--output',type=Path,required=True);p.add_argument('--trials',type=int,default=10);p.add_argument('--seed',type=int,default=20261204)
    args=p.parse_args();run(args.output,args.trials,args.seed)
