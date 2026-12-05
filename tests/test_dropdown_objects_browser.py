import copy
import json
from pathlib import Path
from types import SimpleNamespace
import pytest
from agent_framework import ActionCommand
from core.page_objects import (
    POConfig,
    PageObjectRuntime,
    POGenerator,
    TraceAnalyzer,
    validate_po,
)
from core.dropdown_objects import observe_dropdowns, DropdownAnalyzer
from infrastructure.browser_drivers import PlaywrightDriver

HTML = """<html><body><section id="first"></section><section id="second"></section><script>
window.reject=false;
function render(root,value){root.innerHTML='<div><div title="'+value+'">'+value+'</div><svg><title>Choose destination</title></svg></div>';
root.firstChild.onclick=()=>{root.innerHTML='<div aria-expanded="true" aria-controls="portal"><input placeholder="Search"></div>';
const menu=document.createElement('div');menu.id='portal';menu.setAttribute('role','dialog');
for(const name of ['Todo','Done','Review']){const op=document.createElement('div');op.setAttribute('name',name);op.textContent=name;
op.onclick=()=>{if(window.reject){window.reject=false;return;}menu.remove();render(root,name);};menu.append(op);}document.body.append(menu);};}
render(document.querySelector('#first'),'Todo');render(document.querySelector('#second'),'Todo');
</script></body></html>"""


@pytest.fixture
def browser(tmp_path):
    driver = PlaywrightDriver(headless=True, timeout_ms=1000)
    driver._wait_networkidle = lambda *a, **k: None
    driver.page_objects = PageObjectRuntime(
        driver, POConfig(True, True, True, str(tmp_path / "po"))
    )
    driver.page.set_content(HTML)
    yield driver
    driver.close()


def select(driver, index, value="Done"):
    component = observe_dropdowns(driver.page)[index]
    runtime = driver.page_objects.dropdown

    def explore():
        state = runtime.probe(component, value)
        for kind in (["option"] if state["open"] else ["anchor", "option"]):
            target = runtime.bind(component, kind, value)
            target.evaluate('(e)=>e.setAttribute("data-test-action","yes")')
            try:
                driver.execute(
                    ActionCommand(
                        "task", "click", {"selector": '[data-test-action="yes"]'}
                    )
                )
            finally:
                driver.page.locator("[data-test-action]").evaluate_all(
                    '(es)=>es.forEach(e=>e.removeAttribute("data-test-action"))'
                )

    return runtime.select_option(component, value, "task", explore)


def test_generate_rebind_different_component_and_parameter(browser, tmp_path):
    assert select(browser, 0)
    entry = next(iter(browser.page_objects.repository.entries.values()))
    validate_po(entry["definition"])
    assert select(browser, 1, "Review")
    assert browser.page_objects.dropdown.last_outcome["replayed"]
    assert entry["successes"] == 1
    assert browser.page.locator("#second [title]").get_attribute("title") == "Review"
    traces = [
        json.loads(p.read_text()) for p in (tmp_path / "po/traces").glob("*.json")
    ]
    assert len(traces) == 2 and all(DropdownAnalyzer.qualifies(t) for t in traces)
    assert len({t["actions"][0]["component_id"] for t in traces}) == 2
    definition = json.dumps(entry["definition"])
    assert (
        "Done" not in definition
        and "Review" not in definition
        and "#first" not in definition
    )
    assert all(a["api_evidence"] == [] for t in traces for a in t["actions"])


def test_failure_quarantine_fallback_persisted(browser, tmp_path):
    assert select(browser, 0)
    browser.page.evaluate("window.reject=true")
    assert select(browser, 1)
    outcome = browser.page_objects.dropdown.last_outcome
    assert not outcome['replayed'] and outcome['fallback'] and outcome['completed']
    assert outcome['failure'] == 'postcondition_failure'
    assert outcome['classification'] == 'temporarily_failed'
    entry = next(iter(browser.page_objects.repository.entries.values()))
    assert not entry["unreliable"] and entry["failures"] == 1
    browser.page.set_content(HTML)
    browser.page_objects = PageObjectRuntime(
        browser, POConfig(False, False, True, str(tmp_path / "po"))
    )
    assert select(browser, 0, "Review")
    assert browser.page_objects.dropdown.last_outcome["replayed"]
    assert next(iter(browser.page_objects.repository.entries.values()))["failures"] == 1


def test_reuse_only_and_record_only(browser, tmp_path):
    assert select(browser, 0)
    browser.page_objects = PageObjectRuntime(
        browser, POConfig(False, False, True, str(tmp_path / "po"))
    )
    assert select(browser, 1)
    assert browser.page_objects.dropdown.last_outcome["replayed"]
    browser.page.set_content(HTML)
    browser.page_objects = PageObjectRuntime(
        browser, POConfig(True, False, False, str(tmp_path / "other"))
    )
    assert select(browser, 0)
    assert not browser.page_objects.repository.entries


@pytest.mark.parametrize(
    "mutation",
    [
        "order",
        "component",
        "task",
        "gap",
        "parameter",
        "failed",
        "page",
        "continuity",
        "extra",
    ],
)
def test_analyzer_rejects_unobserved_or_mixed_trace(browser, tmp_path, mutation):
    assert select(browser, 0)
    trace = json.loads(next((tmp_path / "po/traces").glob("*.json")).read_text())
    a, b = trace["actions"]
    if mutation == "order":
        trace["actions"].reverse()
    elif mutation == "component":
        b["component_id"] = "other"
    elif mutation == "task":
        b["task_id"] = "other"
    elif mutation == "gap":
        b["sequence"] += 1
    elif mutation == "parameter":
        b["parameters"] = {"option": "literal"}
    elif mutation == "failed":
        b["validated"] = False
    elif mutation == "page":
        b["page_after"] = "other"
    elif mutation == "continuity":
        b["before"]["option_matches"] = 2
    elif mutation == "extra":
        trace["actions"].append(copy.deepcopy(b))
    assert not TraceAnalyzer.qualifies(trace)
    assert POGenerator.generate(trace) is None


def test_structural_and_semantic_mismatch_does_not_replay(browser):
    assert select(browser, 0)
    browser.page.locator("#second svg title").evaluate(
        '(e)=>e.textContent="Another operation"'
    )
    assert select(browser, 1)
    assert not browser.page_objects.dropdown.last_outcome["replayed"]


def test_failed_api_cannot_generate(browser):
    original = browser._execute

    def failure(command):
        result = original(command)
        result.extra["has_api_failure"] = True
        return result

    browser._execute = failure
    assert not select(browser, 0)  # A failed request cannot pass using UI state alone.
    assert not browser.page_objects.repository.entries


@pytest.mark.parametrize("po_enabled", [True, False])
def test_production_reasoning_uses_planning_goal_and_preserves_baseline(
    browser, tmp_path, po_enabled
):
    from agent_framework import (
        TaskGraph,
        ResourcePool,
        TaskOrchestrator,
        PlanningStatus,
    )
    from strategies.dropdown_tasks import submit_dropdown_goal
    from main import _reason_and_act

    fixture = tmp_path / "task.html"
    fixture.write_text(
        HTML.replace("render(document.querySelector('#second'),'Todo');", "")
    )
    tree = TaskGraph()
    runtime = SimpleNamespace(
        browser=browser,
        planning_tree=tree,
        orchestrator=TaskOrchestrator(tree, ResourcePool()),
    )
    if not po_enabled:
        browser.page_objects = None
    node = submit_dropdown_goal(
        runtime,
        goal="Choose destination Review",
        start_url=fixture.as_uri(),
        component_label="Choose destination",
        option="Review",
    )
    ctx = SimpleNamespace(runtime=runtime)
    assert _reason_and_act(ctx, None, {}) == "CONTINUE"
    assert node.status == PlanningStatus.SUCCESS
    assert ctx._dropdown_last_result["completed"]
    assert browser.page.locator("#first [title]").get_attribute("title") == "Review"


def task_context(driver, monkeypatch, memory_enabled=True, po_enabled=True):
    from agent_framework import TaskGraph, TaskOrchestrator, ResourcePool
    from core.component_memory import ComponentInteractionMemory
    graph = TaskGraph()
    runtime = SimpleNamespace(browser=driver, planning_tree=graph,
                              orchestrator=TaskOrchestrator(graph, ResourcePool()))
    ctx = SimpleNamespace(runtime=runtime, _loop_ctx=SimpleNamespace(
        component_memory=ComponentInteractionMemory()))
    original = driver.execute
    def execute(command):
        if command.action_name == "navigate":
            driver.page.set_content(HTML)
            return SimpleNamespace(success=True)
        return original(command)
    monkeypatch.setattr(driver, "execute", execute)
    monkeypatch.setenv("COMPONENT_MEMORY_ENABLED", "1" if memory_enabled else "0")
    if not po_enabled:
        driver.page_objects = None
    return ctx


def run_task(ctx, goal, option="Done"):
    from strategies.dropdown_tasks import submit_dropdown_goal, execute_pending_dropdown_goal
    # Use one visible matching component, as the real task does.
    original_label = "Choose destination"
    ctx.runtime.browser.page.evaluate("() => {}")
    # Narrow the fixture observer to the first component; all execution is production.
    submit_dropdown_goal(ctx.runtime, goal=goal, start_url="http://fixture/"+goal,
                         component_label=original_label, option=option)
    return execute_pending_dropdown_goal(ctx)


@pytest.mark.parametrize("group", ["A", "B", "C"])
def test_task_strategy_actual_reuse_mechanism(browser, monkeypatch, group):
    import strategies.dropdown_tasks as tasks
    observe = tasks.observe_dropdowns
    monkeypatch.setattr(tasks, "observe_dropdowns", lambda page: observe(page)[:1])
    ctx = task_context(browser, monkeypatch, memory_enabled=group!="A", po_enabled=group=="C")
    assert run_task(ctx, "cold")
    assert ctx._dropdown_last_result["provenance"]["mechanism"] == "exploration"
    assert run_task(ctx, "warm", "Review")
    record = ctx._dropdown_last_result
    assert record["provenance"]["mechanism"] == {
        "A":"exploration", "B":"component_memory", "C":"generated_po"}[group]
    assert record["provenance"]["memory_attempted"] == (group=="B")
    assert bool(ctx._loop_ctx.component_memory._entries) == (group!="A")


def test_task_strategy_po_failure_uses_existing_memory(browser, monkeypatch):
    import strategies.dropdown_tasks as tasks
    observe = tasks.observe_dropdowns
    monkeypatch.setattr(tasks, "observe_dropdowns", lambda page: observe(page)[:1])
    ctx = task_context(browser, monkeypatch)
    assert run_task(ctx, "cold")
    # Fail a compatible PO before dispatch; its callback must consult real memory.
    dropdown = browser.page_objects.dropdown
    operation = dropdown.operation
    def fail_replay(component, value, task, callback, replay=False):
        if replay:
            raise ValueError("injected replay failure")
        return operation(component, value, task, callback, replay)
    monkeypatch.setattr(dropdown, "operation", fail_replay)
    assert run_task(ctx, "warm")
    record = ctx._dropdown_last_result
    assert record["po_outcome"]["fallback"]
    assert record["provenance"]["mechanism"] == "component_memory"
    assert record["provenance"]["memory_success"]
    assert next(iter(browser.page_objects.repository.entries.values()))["failures"] == 1


@pytest.mark.parametrize('mutation', ['passive', 'attribute', 'role', 'name_format'])
def test_context_adaptation_requires_real_postconditions(browser, mutation):
    browser.page.set_content(HTML.replace("op.setAttribute('name',name);", "op.setAttribute('name',name);op.setAttribute('role','option');"))
    assert select(browser, 0)
    if mutation == 'passive':
        browser.page.locator('#second > div').evaluate("e=>e.append(document.createElement('span'))")
    elif mutation == 'name_format':
        browser.page.locator('#second svg title').evaluate("e=>e.textContent='CHOOSE DESTINATION!'")
    else:
        browser.page.evaluate('''kind=>{new MutationObserver(()=>{
          const menu=document.querySelector('#portal');if(!menu)return;
          if(kind==='role')menu.setAttribute('role','menu');
          else for(const e of menu.querySelectorAll('[name]')){
            e.setAttribute('aria-label',e.getAttribute('name'));e.removeAttribute('name');}
        }).observe(document.body,{subtree:true,childList:true});}''',mutation)
    assert select(browser, 1)
    outcome=browser.page_objects.dropdown.last_outcome
    assert outcome['replayed'] and outcome['binding_classification']=='adaptable'
    assert browser.page.locator('#second [title]').get_attribute('title')=='Done'
    assert not next(iter(browser.page_objects.repository.entries.values()))['unreliable']


def test_incompatible_portal_does_not_click_option_or_quarantine_definition(browser):
    assert select(browser, 0)
    browser.page.evaluate('''()=>{new MutationObserver(()=>{
      const menu=document.querySelector('#portal');if(menu)menu.setAttribute('role','toolbar');
    }).observe(document.body,{subtree:true,childList:true});}''')
    # Original exploration may finish the task; it cannot count as valid PO reuse.
    select(browser, 1)
    entry=next(iter(browser.page_objects.repository.entries.values()))
    assert entry['reuse_history'][-1]['reason']=='semantic_incompatibility'
    assert not entry['unreliable']
    trace=browser.page_objects.dropdown.replay_evidence
    assert trace['classification']=='incompatible'


def test_ambiguous_semantic_option_is_rejected(browser):
    assert select(browser, 0)
    browser.page.evaluate('''()=>{new MutationObserver(()=>{
      const menu=document.querySelector('#portal');if(menu && !menu.dataset.duplicated){
        menu.dataset.duplicated='true';menu.append(menu.querySelector('[name="Done"]').cloneNode(true));}
    }).observe(document.body,{subtree:true,childList:true});}''')
    with pytest.raises(ValueError):
        select(browser, 1)
    assert not browser.page_objects.dropdown.last_outcome['completed']
    assert not next(iter(browser.page_objects.repository.entries.values()))['unreliable']


def test_2xx_mutation_without_persistence_evidence_is_uncertain_and_not_repeated(browser):
    assert select(browser, 0)
    execute=browser._execute
    def mutation(command):
        result=execute(command)
        result.extra['api_requests']=[SimpleNamespace(method='PATCH',status=200,failed=False)]
        return result
    browser._execute=mutation
    assert not select(browser, 1)
    outcome=browser.page_objects.dropdown.last_outcome
    assert outcome['persistence']=='uncertain'
    assert outcome['failure']=='persistence_uncertain'
    assert not outcome['completed'] and not outcome['fallback']
    assert browser.page.locator('#second [title]').get_attribute('title')=='Done'
    entry=next(iter(browser.page_objects.repository.entries.values()))
    assert not entry['unreliable']
    assert entry['reuse_history'][-1]['reason']=='persistence_uncertain'


def test_environment_revalidation_reuses_previously_failed_binding(browser):
    assert select(browser, 0)
    browser.page.evaluate('window.reject=true')
    assert select(browser, 1)
    repo=browser.page_objects.repository
    entry=next(iter(repo.entries.values()))
    context=entry['reuse_history'][-1]['context']
    assert not repo.available(entry['definition']['id'],context)
    browser.page.evaluate("render(document.querySelector('#second'),'Todo')")
    repo.revalidate_context(context,'application-state-recovered')
    assert select(browser, 1)
    assert browser.page_objects.dropdown.last_outcome['replayed']
    assert entry['successes']==1 and entry['failures']==1
    assert len(entry['reuse_history'])==2
    assert entry['reuse_history'][0]['source_trace_id']==entry['reuse_history'][1]['source_trace_id']


@pytest.mark.parametrize('policy', ['strict', 'context'])
def test_task_fallback_is_independent_of_po_binding_contract(browser, monkeypatch, policy):
    """A rejected PO must not impose its replay binding contract on exploration."""
    import strategies.dropdown_tasks as tasks
    if policy == 'strict':
        from experiments.context_po.baseline.page_objects import PageObjectRuntime as StrictRuntime
        browser.page_objects = StrictRuntime(browser, browser.page_objects.config)
    observe = tasks.observe_dropdowns
    monkeypatch.setattr(tasks, 'observe_dropdowns', lambda page: observe(page)[:1])
    ctx = task_context(browser, monkeypatch)
    assert run_task(ctx, 'cold')
    execute = browser.execute
    def drift(command):
        result = execute(command)
        if command.action_name == 'navigate' and command.goal_id == 'warm':
            browser.page.evaluate('''() => {
              new MutationObserver(() => {
                for (const e of document.querySelectorAll('#portal > [name="Done"]')) {
                  e.removeAttribute('name'); e.setAttribute('role','option');
                  e.setAttribute('aria-label','Done');
                }
              }).observe(document.body,{childList:true,subtree:true});
            }''')
        return result
    monkeypatch.setattr(browser, 'execute', drift)
    assert run_task(ctx, 'warm')
    result = ctx._dropdown_last_result
    assert result['provenance']['exploration_success']
    assert not result['po_outcome']['replayed']
    assert result['po_outcome']['fallback']
