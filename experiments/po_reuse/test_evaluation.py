"""Checks that protect the validity of the ablation and independent oracles."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

from experiments.po_reuse.evaluate import coverage_summary, score
from experiments.po_reuse.analyze import analyze


@pytest.mark.parametrize('group,expected', [('A', False), ('B', True), ('C', True)])
def test_process_local_memory_ablation(tmp_path, group, expected):
    code = '''
import sys
from pathlib import Path
from experiments.po_reuse.worker import instrument
from core.component_memory import build_component_signature
from core.agent_logic import AgentLoopContext
counters,event,stream=instrument(sys.argv[1],Path(sys.argv[2]),7)
# The dataclass factory was bound before instrumentation; method patching must
# still disable that instance. Rebinding only the imported class would not.
memory=AgentLoopContext().component_memory
sig=build_component_signature(field_type='text',semantic_role='NAME')
memory.remember_success(sig,'type_enter')
assert (memory.suggest(sig) is not None) == (sys.argv[3]=='True')
stream.close()
'''
    subprocess.run([sys.executable, '-c', code, group, str(tmp_path), str(expected)], check=True)


def test_oracle_requires_persisted_effects():
    tasks = [dict(id='date', family='DatePicker', card_id='c'),
             dict(id='move', family='Dropdown', card_id='c', target_list_id='done'),
             dict(id='form', family='Multi-step Form', board_id='b', seed_card_id='c')]
    card = dict(id='c', board_id='b', list_id='todo', due_date=None, has_description=False)
    assert not any(t['completed'] for t in score(tasks, {'cards': [card]}))
    card.update(due_date='2027-01-01', list_id='done', has_description=True)
    # Editing the seed card alone must not satisfy the create+description chain.
    assert [t['completed'] for t in score(tasks, {'cards': [card]})] == [True, True, False]
    created = dict(card, id='new')
    assert all(t['completed'] for t in score(tasks, {'cards': [card, created]}))


def test_coverage_line_coalescing_and_scope():
    file = dict(s={'0': 1, '1': 0, '2': 0},
                statementMap={'0': {'start': {'line': 1}}, '1': {'start': {'line': 1}},
                              '2': {'start': {'line': 2}}}, f={'0': 0}, b={'0': [1, 0]})
    result = coverage_summary({'api/test.js': file, 'browser/src/test.js': file})
    assert result['server']['lines'] == dict(covered=1, total=2, rate=.5)
    assert result['combined']['statements']['total'] == 6
    assert result['browser']['branches']['covered'] == 1


def test_incomplete_suite_cannot_be_reported_as_final(tmp_path):
    (tmp_path/'manifest.json').write_text(json.dumps({'status': 'failed'}))
    with pytest.raises(ValueError, match='completed suite'):
        analyze(tmp_path)
    assert not (tmp_path/'summary.json').exists()
