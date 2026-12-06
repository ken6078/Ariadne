"""Candidate equivalence never grants live binding or compatibility."""
import copy
import json
from pathlib import Path

import pytest

from core.semantic_identity import canonical_semantic_name, form_candidate_identity
from core.form_objects import compare_form, FormGenerator
from core.page_objects import PORepository
from tests.test_inline_form_objects import browser, learn


@pytest.mark.parametrize('name', ['Add List', 'Add list', 'ADD LIST', '  Add list\n',
                                   'Add\t  \nlist', 'Add\u00a0list'])
def test_canonical_candidate_name(name):
    assert canonical_semantic_name(name) == 'add list'


def test_unicode_normalization():
    assert canonical_semantic_name(' CAFÉ ') == canonical_semantic_name('cafe\u0301') == 'café'
    assert canonical_semantic_name('Straße') == canonical_semantic_name('STRASSE')


@pytest.mark.parametrize('name', ['Add lists', 'Add-list', 'Add list!', 'Add', 'Other list'])
def test_no_substring_fuzzy_or_punctuation_matching(name):
    assert canonical_semantic_name(name) != 'add list'


def test_derivation_preserves_generated_definition_and_legacy_repository(tmp_path):
    trace=json.loads((Path(__file__).parent/'fixtures/list_creation_trace.json').read_text())
    po=FormGenerator.generate(trace)
    raw=copy.deepcopy(po)
    repository=PORepository(tmp_path);repository.save(po)
    restored=PORepository(tmp_path).search(component_type='multi-step-form')[0]
    assert form_candidate_identity(restored['steps'][0]['label'],restored['steps'][-1]['label']) == ('add list','add list')
    assert po == restored == raw
    assert restored['steps'][0]['label'] == 'Add List'


@pytest.mark.parametrize('mutation',['role','interaction','structure','missing-option','ambiguous'])
def test_candidate_equality_cannot_override_contract(mutation):
    trace=json.loads((Path(__file__).parent/'fixtures/list_creation_trace.json').read_text())
    po=FormGenerator.generate(trace);live=copy.deepcopy(trace['actions'][0]['after'])
    assert form_candidate_identity(po['steps'][0]['label'],po['steps'][-1]['label']) == form_candidate_identity('Add list','Add list')
    if mutation=='role':live['root_role']='toolbar'
    elif mutation=='interaction':live['fields'][0]['readonly']=True
    elif mutation=='structure':live['shape'].append('button')
    elif mutation=='missing-option':live['buttons'].pop()
    elif mutation=='ambiguous':live['ambiguous']=True
    assert not compare_form(po['features'],live).allowed


def test_canonical_retrieval_still_runs_live_rebinding(browser):
    form=learn(browser)
    # Passive wrappers require normal ContextAwarePO-v2 adaptation.
    browser.page.locator('form').evaluate("e=>e.append(document.createElement('span'))")
    def fallback():raise AssertionError('Exploration is not PO reuse')
    assert form.submit({'Title':'Beta'},'warm',fallback,lambda:'verified',
                       identity=dict(opener='  REVEAL ',submit='commit'))
    assert form.last_outcome['attempted'] and form.last_outcome['replayed']
    assert form.last_outcome['dynamic_rebound'] and not form.last_outcome['fallback']


@pytest.mark.parametrize('mutation',['role','owner','board','multiple-targets','interaction','raw-live-name'])
def test_retrieved_candidate_rejects_incompatible_live_target(browser,mutation):
    form=learn(browser)
    if mutation=='role':
        browser.page.evaluate("const d=document.createElement('div');d.role='dialog';document.querySelector('form').replaceWith(d);d.append(document.createElement('form'));d.firstChild.innerHTML='<input name=title placeholder=Title><button type=submit>Commit</button>'")
    elif mutation=='owner':
        browser.page.evaluate("document.querySelector('form').insertAdjacentHTML('afterend','<form><input name=title placeholder=Title><button type=submit>Commit</button></form>')")
    elif mutation=='board':browser.page.goto('http://forms.test/parent/8')
    elif mutation=='multiple-targets':
        browser.page.evaluate("document.body.prepend(document.querySelector('button').cloneNode(true))")
    elif mutation=='interaction':browser.page.locator('input').evaluate('e=>e.readOnly=true')
    elif mutation=='raw-live-name':browser.page.locator('button').first.evaluate("e=>e.textContent='REVEAL'")
    completed=form.submit({'Title':'Beta'},'warm',lambda:None,lambda:'uncertain',
                          identity=dict(opener='reveal',submit='COMMIT'))
    assert form.last_outcome['attempted']
    assert not completed and not form.last_outcome['replayed']
    assert browser.page.locator('#created').inner_text()==''
    assert next(iter(form.runtime.repository.entries.values()))['reuse_history'][-1]['success'] is False


def test_dialog_retrieval_uses_canonical_candidate_and_exact_live_controls(browser):
    from core.form_objects import button, field
    html='''<button onclick="document.querySelector('[role=dialog]').hidden=false">Reveal</button>
    <div role="dialog" hidden><form onsubmit="event.preventDefault();document.querySelector('#created').textContent=this.title.value;this.closest('[role=dialog]').hidden=true">
    <input name="title" placeholder="Title"><button type="submit">Commit</button></form></div><p id="created"></p>'''
    browser.page.set_content(html)
    form=browser.page_objects.form
    def explore():
        form.dispatch('cold','click',button(browser.page,'Reveal',False))
        form.dispatch('cold','fill',field(browser.page,'Title'),'Alpha')
        form.dispatch('cold','click',button(browser.page,'Commit'))
    assert form.submit({'Title':'Alpha'},'cold',explore,lambda:'verified',identity=dict(opener='Reveal',submit='Commit'))
    browser.page.set_content(html)
    def fallback():raise AssertionError('Dialog must replay')
    assert form.submit({'Title':'Beta'},'warm',fallback,lambda:'verified',identity=dict(opener='reveal',submit='COMMIT'))
    assert form.last_outcome['attempted'] and form.last_outcome['replayed'] and not form.last_outcome['fallback']
    assert browser.page.locator('#created').inner_text()=='Beta'


def test_canonical_candidate_cannot_switch_owner_mid_replay(browser,monkeypatch):
    form=learn(browser)
    dispatch=form.dispatch
    def changed_owner(*args,**kwargs):
        dispatch(*args,**kwargs)
        if args[1]=='click':
            browser.page.locator('form').evaluate("e=>e.__poFormId='foreign-owner'")
    monkeypatch.setattr(form,'dispatch',changed_owner)
    assert not form.submit({'Title':'Beta'},'warm',lambda:None,lambda:'uncertain',identity=dict(opener='reveal',submit='commit'))
    assert form.last_outcome['attempted'] and not form.last_outcome['replayed']
    assert browser.page.locator('#created').inner_text()==''
