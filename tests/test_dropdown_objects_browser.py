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
    assert browser.page_objects.dropdown.last_outcome == dict(
        replayed=False, fallback=True, completed=True
    )
    entry = next(iter(browser.page_objects.repository.entries.values()))
    assert entry["unreliable"] and entry["failures"] == 1
    browser.page.set_content(HTML)
    browser.page_objects = PageObjectRuntime(
        browser, POConfig(False, False, True, str(tmp_path / "po"))
    )
    assert select(browser, 0, "Review")
    assert not browser.page_objects.dropdown.last_outcome["replayed"]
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
