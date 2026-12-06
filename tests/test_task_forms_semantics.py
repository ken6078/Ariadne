"""Real browser bindings; ownership evidence, abstention and shared replay lookup."""
import pytest
from playwright.sync_api import sync_playwright
from core.task_forms import button, shared_bindings


@pytest.fixture
def page():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        page = browser.new_page()
        page.route('http://task.test/**', lambda route: route.fulfill(body='<body></body>', content_type='text/html'))
        page.goto('http://task.test/projects/7')
        yield page
        browser.close()


def owner_context():
    return dict(start_url='http://task.test/projects/7', owner_href='/projects/7/settings',
                owner_description='[Selected Project]')


@pytest.mark.parametrize('wrapper', ['', '<div><span>WRAP</span>{content}</div>'])
@pytest.mark.parametrize('reverse', [False, True])
def test_duplicate_names_bind_to_parent_ownership_across_structure_and_order(page, wrapper, reverse):
    wrong = '<aside><h2>All projects</h2><a href="/projects/8/settings">Settings</a><button id="global">Add Board</button></aside>'
    content = '<div>[Selected Project]</div><a href="/projects/7/settings">Project Settings</a><button id="owned">Add Board</button>'
    owned = '<section>' + (wrapper.replace('{content}', content) if wrapper else content) + '</section>'
    page.set_content(owned + wrong if reverse else wrong + owned)
    evidence = []
    assert button(page, 'Add Board', False, context=owner_context(), evidence=evidence).get_attribute('id') == 'owned'
    assert evidence[0]['reason'] == 'unique-local-resource-owner'
    assert sum(c['eligible'] for c in evidence[0]['candidates']) == 1


def test_different_named_semantic_regions(page):
    page.set_content('<nav aria-label="All projects"><button>Add Board</button></nav>'
                     '<main aria-labelledby="title"><h1 id="title">Current project</h1><button id="owned">Add Board</button></main>')
    assert button(page, 'Add Board', False, context={'region_name': 'Current project'}).get_attribute('id') == 'owned'


@pytest.mark.parametrize('html', [
    '<aside><button>Add Board</button></aside><main><button>Add Board</button></main>',
    '<section>[Selected Project]<a href="/projects/7/settings">Settings</a><button>Add Board</button><button>Add Board</button></section>',
    '<div>[Selected Project]<a href="/projects/7/settings">Settings</a><aside><button>Add Board</button></aside><main><button>Add Board</button></main></div>',
    '<section>[Selected Project]<a href="/projects/7/settings">Settings</a><button>Add Board</button></section>' * 2,
])
def test_insufficient_or_conflicting_ownership_abstains_and_keeps_all_candidates(page, html):
    page.set_content(html)
    evidence = []
    with pytest.raises(ValueError, match='Missing or ambiguous task button'):
        button(page, 'Add Board', False, context=owner_context(), evidence=evidence)
    assert evidence[0]['selected'] is None
    assert len(evidence[0]['candidates']) == 2


@pytest.mark.parametrize('hidden', ['', '<button hidden>Add Board</button>', '<div style="display:none"><button>Add Board</button></div>'])
def test_unique_visible_accessible_button_and_hidden_duplicates(page, hidden):
    page.set_content(hidden + '<button id="only" aria-labelledby="label">+</button><span id="label">Add Board</span>')
    assert button(page, 'Add Board', False).get_attribute('id') == 'only'


def test_even_single_candidate_must_satisfy_explicit_task_preconditions(page):
    page.set_content('<button>Add Board</button>')
    with pytest.raises(ValueError):
        button(page, 'Add Board', False, context=owner_context())
    with pytest.raises(ValueError):
        button(page, 'Add Board', False, context={'start_url': 'http://task.test/projects/8'})


def test_po_lookup_uses_identical_binder_ignores_learned_features_and_restores(page):
    import core.form_objects as po
    previous = po.button
    page.set_content('<aside><button>Add Board</button></aside><main>[Selected Project]'
                     '<a href="/projects/7/settings">Settings</a><button id="owned">Add Board</button></main>')
    evidence = []
    with pytest.raises(RuntimeError):
        with shared_bindings(page, owner_context(), evidence):
            assert po.button(page, 'Add Board', False, {'classes': 'misleading-learned-class'}).get_attribute('id') == 'owned'
            raise RuntimeError('exercise cleanup')
    assert po.button is previous
    assert evidence[0]['adapter'] == 'live-semantic-v2'


@pytest.mark.parametrize('group', ['A', 'B', 'C'])
def test_add_list_shared_definition_uses_accessible_name_not_title(page, group):
    from experiments.abc_harness.protocol import task, METHODS
    assert group in METHODS
    spec = task('list', 'http://task.test', '/boards/7', 'New list', 'cold')
    page.goto(spec['start_url'])
    page.set_content('<button id="add" title="Add List"><svg></svg><span>Add list</span></button>')
    assert spec['opener'] == spec['submit_label'] == 'Add list'
    assert button(page, spec['opener'], False, context=spec).get_attribute('id') == 'add'
    assert 'button "Add list"' in page.locator('body').aria_snapshot()
    with pytest.raises(ValueError, match='Missing or ambiguous task button: Add List'):
        button(page, 'Add List', False, context=spec)


@pytest.mark.parametrize('hidden', ['', '<button hidden>Add list</button>',
                                  '<div style="display:none"><button>Add list</button></div>'])
def test_add_list_unique_visible_target_and_board_context(page, hidden):
    page.goto('http://task.test/boards/7')
    page.set_content(hidden + '<button id="only" title="Add List">Add list</button>')
    assert button(page, 'Add list', False, context={'start_url': page.url}).get_attribute('id') == 'only'
    with pytest.raises(ValueError):
        button(page, 'Add list', False, context={'start_url': 'http://task.test/boards/8'})


def test_add_list_multiple_visible_targets_abstain(page):
    page.set_content('<button>Add list</button><button>Add list</button>')
    evidence = []
    with pytest.raises(ValueError):
        button(page, 'Add list', False, evidence=evidence)
    assert evidence[0]['selected'] is None
    assert len(evidence[0]['candidates']) == 2


def test_add_list_submit_is_owned_by_unique_open_form(page):
    page.set_content('<button id="outside">Add list</button>'
                     '<form><input placeholder="Name"><button id="inside" type="submit">Add list</button></form>')
    assert button(page, 'Add list').get_attribute('id') == 'inside'
    page.set_content('<form><input><button type="submit">Add list</button></form>' * 2)
    with pytest.raises(ValueError, match='Missing or ambiguous task form'):
        button(page, 'Add list')


def po_button(page, label='Add List', context=None, evidence=None):
    import core.form_objects as po
    with shared_bindings(page, context or {}, evidence if evidence is not None else []):
        return po.button(page, label, False)


def test_canonical_live_binding_retains_distinct_evidence_and_exact_name(page):
    from core.live_semantics import source_reference
    page.set_content('<button id="add" title="Add List" aria-label="Add list">Visible action</button>')
    evidence = []
    with source_reference({'id':'po-1','source_trace_id':'original-trace'}, 0):
        target = po_button(page, evidence=evidence)
    assert target.get_attribute('id') == 'add'
    record, = evidence
    live, = record['candidates']
    assert live['raw_accessible_name'] == 'Add list'
    assert live['visible_text'] == 'Visible action'
    assert live['dom_title'] == 'Add List'
    assert live['canonical_identity'] == 'add list'
    assert record['raw_source_label'] == 'Add List'
    assert record['source_reference']['source_trace_id'] == 'original-trace'
    assert record['live_locator'] == dict(role='button', name='Add list', exact=True)


@pytest.mark.parametrize('html', [
    '<a href="#">Add list</a>',
    '<button title="Add List" aria-label="Delete list">Add list</button>',
    '<button></button>',
    '<button title="Add List"></button>',
    '<button disabled>Add list</button>',
    '<button>Add list</button><button>ADD LIST</button>',
    '<div role="button" aria-disabled="true">Add list</div>',
])
def test_canonical_binding_rejects_without_actions(page, html):
    page.set_content(html)
    page.evaluate('window.actions=0;document.addEventListener("click",()=>window.actions++)')
    with pytest.raises(ValueError):
        po_button(page)
    assert page.evaluate('window.actions') == 0


def test_canonical_role_and_owner_filtering(page):
    page.set_content('<a href="#">ADD LIST</a><aside><button>Add list</button></aside>'
                     '<main aria-label="Current Board"><button id="owned">ADD LIST</button></main>')
    assert po_button(page, context={'region_name':'Current Board'}).get_attribute('id') == 'owned'
    for context in ({'region_name':'Other Board'}, {'start_url':'http://task.test/boards/8'}):
        with pytest.raises(ValueError):
            po_button(page, context=context)


def test_canonical_ambiguous_ownership_abstains(page):
    page.set_content('<main aria-label="Board"><button>Add list</button><button>ADD LIST</button></main>')
    with pytest.raises(ValueError):
        po_button(page, context={'region_name':'Board'})


def test_dynamic_dom_cannot_redirect_pinned_binding(page):
    page.set_content('<button id="original">Add list</button>')
    target = po_button(page)
    page.set_content('<button id="replacement">Add list</button>')
    # The previously authorized node remains detached, rather than re-resolving
    # an index or a name to a new, unvalidated owner.
    assert not target.evaluate('e=>e.isConnected')
    assert po_button(page).get_attribute('id') == 'replacement'


@pytest.mark.parametrize('name', ['Settings: Users', 'Add: Board', 'Say "hello": Users', "Owner's: Board"])
def test_unrelated_yaml_quoted_buttons_do_not_block_exact_live_binding(page, name):
    page.goto('http://task.test/boards/7')
    page.set_content('<button id="unrelated"></button><main aria-label="Current Board">'
                     '<button id="add" title="Add List">Add list</button></main>')
    page.locator('#unrelated').evaluate('(e,name)=>e.textContent=name', name)
    evidence = []
    target = po_button(page, context={'start_url':page.url, 'region_name':'Current Board'}, evidence=evidence)
    assert target.get_attribute('id') == 'add'
    record, = evidence
    assert record['parsing_errors'] == []
    assert record['canonical_identity'] == record['candidates'][0]['canonical_identity'] == 'add list'
    assert record['live_locator'] == dict(role='button', name='Add list', exact=True)


def test_invalid_candidate_continues_discovery_but_cannot_hide_duplicate(page, monkeypatch):
    from playwright.sync_api import Locator
    original = Locator.aria_snapshot
    def malformed(self, *args, **kwargs):
        if self.get_attribute('id') == 'unknown':
            return "- 'button broken"
        return original(self, *args, **kwargs)
    monkeypatch.setattr(Locator, 'aria_snapshot', malformed)
    page.set_content('<button id="unknown">Other</button><button>Add list</button>')
    page.evaluate('window.actions=0;document.addEventListener("click",()=>window.actions++)')
    evidence = []
    with pytest.raises(ValueError, match='Unresolved accessibility candidates'):
        po_button(page, evidence=evidence)
    record, = evidence
    assert record['selected'] is None
    assert record['candidates'][0]['raw_accessible_name'] == 'Add list'
    assert record['parsing_errors'][0]['snapshot'] == "- 'button broken"
    assert page.evaluate('window.actions') == 0
