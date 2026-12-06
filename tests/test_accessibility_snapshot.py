"""YAML quoting and accessibility-name quoting are independent layers."""
import json

import pytest
import yaml

from core.live_semantics import parse_accessibility_snapshot


@pytest.mark.parametrize('key', [
    'button "Add list"',
    "'button \"Add list\"'",
    json.dumps('button "Add list"'),
    "'button \"Settings: Users\"'",
    "'button \"Add: Board\"'",
    "'button \"Owner''s: Board\"'",
])
def test_yaml_keys(key):
    nodes, errors = parse_accessibility_snapshot('- ' + key + ':')
    assert not errors
    decoded = yaml.safe_load('- ' + key + ':')[0]
    name = json.loads(next(iter(decoded))[7:])
    assert nodes == [dict(role='button', name=name, depth=0)]


@pytest.mark.parametrize('quote', ['plain', 'single', 'double'])
@pytest.mark.parametrize('name', ['Say "hello"', 'A\\B', 'Add: Board', '', "Owner's: Board", '中文'])
def test_escaped_names(quote, name):
    key = 'button ' + json.dumps(name, ensure_ascii=False)
    if quote == 'single':
        key = "'" + key.replace("'", "''") + "'"
    elif quote == 'double':
        key = json.dumps(key, ensure_ascii=False)
    elif ': ' in key:
        pytest.skip('colon-space requires YAML quoting')
    nodes, errors = parse_accessibility_snapshot('- ' + key)
    assert not errors
    assert nodes == [dict(role='button', name=name, depth=0)]


def test_nested_controls_and_unrelated_properties():
    nodes, errors = parse_accessibility_snapshot('''- main "Board":
  - heading "Current" [level=1]
  - link "Home":
    - /url: /boards/7
  - textbox "Name": draft
  - text: "Unrelated: text"
  - 'button "Settings: Users"':
    - img
  - button "Add list":
  - button
  - checkbox "Notify" [checked]
''')
    assert not errors
    assert [(n['role'], n['name']) for n in nodes] == [
        ('main', 'Board'), ('heading', 'Current'), ('link', 'Home'),
        ('textbox', 'Name'), ('button', 'Settings: Users'), ('img', ''),
        ('button', 'Add list'), ('button', ''), ('checkbox', 'Notify')]
    assert nodes[5]['depth'] == 2


@pytest.mark.parametrize('bad', ["- 'button unterminated", '- button "bad\\q"',
                               '- button "Bad" garbage', '- [invalid]',
                               '- button "Bad": 123', '- !!python/object:os.system {}'])
def test_malformed_unrelated_item_diagnoses_and_recovers(bad):
    nodes, errors = parse_accessibility_snapshot(bad + '\n- button "Add list":')
    assert any(n['role'] == 'button' and n['name'] == 'Add list' for n in nodes)
    assert errors and errors[0]['line'] == 1
    assert errors[0]['source'] and errors[0]['message']


def test_settings_does_not_hide_add_list():
    nodes, errors = parse_accessibility_snapshot('''- 'button "Settings: Users"':
  - img
- button "Add list":''')
    assert not errors
    assert [n['name'] for n in nodes if n['role'] == 'button'] == ['Settings: Users', 'Add list']


def test_empty_snapshot_has_explicit_diagnostic():
    nodes, errors = parse_accessibility_snapshot('')
    assert nodes == [] and errors
