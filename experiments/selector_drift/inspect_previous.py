"""Reconstruct the 20-opportunity denominator from retained execution evidence."""
import argparse
import json
from pathlib import Path
from core.po_context import compare_features
from experiments.po_reuse.evaluate import write


def inspect(root, output):
    rows = []
    for scenario in ('selector_change', 'equivalent_role_name'):
        for trial in range(10):
            directory = root / scenario / f'trial-{trial}' / 'C'
            read = lambda name: json.loads((directory / name).read_text())
            boundary = read('primary-boundary.json')
            repository = read('Alpha-repository.json')
            definition = next(iter(repository.values()))['definition']
            old = definition['features']['menu_structure']
            outcome = boundary['outcome']
            trace = read('po/traces/' + outcome['trace_id'] + '.json')
            live = trace['actions'][0]['after']['menu_structure']
            match = compare_features(old, live)
            rows.append(dict(scenario=scenario, trial=trial, learned_menu=old, observed_menu=live,
                comparison=dict(classification=match.classification.value, evidence=match.evidence),
                outcome=outcome, primary_reported=boundary['reported_success'],
                trace_actions=[dict(binding=a['binding'], validated=a['validated'],
                    execution_success=a['execution_success']) for a in trace['actions']],
                option_matches=boundary['probe']['option_matches'],
                fault=boundary['fault'], source_trace_id=definition['source_trace_id'],
                replay_trace_id=outcome['trace_id'],
                fallback_complete=read('Beta-task.json')['completed'],
                database_after_fallback=read('Beta-database.json')))
    write(output, rows)
    return rows


if __name__ == '__main__':
    p=argparse.ArgumentParser();p.add_argument('--root',type=Path,default=Path('docs/experiments/full_agent_context_po/raw'))
    p.add_argument('--output',type=Path,required=True);a=p.parse_args();inspect(a.root,a.output)
