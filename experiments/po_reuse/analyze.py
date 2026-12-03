"""Summarize primary real-AUT runs without imputing absent opportunities."""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
import statistics

from experiments.po_reuse.evaluate import write


def describe(values):
    values = [v for v in values if v is not None]
    return dict(n=len(values), mean=statistics.mean(values) if values else None,
                min=min(values) if values else None, max=max(values) if values else None)


def analyze(directory):
    manifest = json.loads((directory/'manifest.json').read_text())
    if manifest.get('status') != 'completed':
        raise ValueError('Only a completed suite can be analyzed; see manifest status/failure')
    runs = json.loads((directory/'runs.json').read_text())
    rows = []
    for run in runs:
        worker = run['worker']
        arm = directory/f"trial-{run['trial']}"/run['group']
        events = [json.loads(line) for line in (arm/'events.jsonl').read_text().splitlines()]
        repository = json.loads((arm/'repository-snapshot.json').read_text())
        rows.append(dict(trial=run['trial'], group=run['group'], completed=run['completed'],
                         task_count=run['task_count'], completion_rate=run['task_completion_rate'],
                         execution_seconds=run['execution_seconds'],
                         browser_actions=worker.get('browser_actions'),
                         javascript_evaluations=worker.get('javascript_evaluations'),
                         executor_commands=worker.get('executor_commands'),
                         llm_calls=worker.get('llm_calls'), llm_tokens=worker.get('llm_tokens'),
                         generated=run['generated'], generation_seconds=run['generation_seconds'],
                         distinct_definitions=len(repository),
                         memory_lookup_hits=sum(e.get('hit', False) for e in events),
                         browser_failed_attempts=sum(e['kind'] == 'browser_action' and e.get('success') is False for e in events),
                         executor_failures=sum(e['kind'] == 'executor' and e.get('success') is False for e in events),
                         reuse_attempts=run['reuse_attempts'], reuse_successes=run['reuse_successes'],
                         reuse_success_rate=run['reuse_success_rate'],
                         server_line_rate=run['coverage']['server']['lines']['rate'],
                         server_branch_rate=run['coverage']['server']['branches']['rate'],
                         browser_line_rate=run['coverage']['browser']['lines']['rate'],
                         failures=run['failure_events'], fallbacks=run['fallback_events']))
    with (directory/'summary.csv').open('w') as output:
        writer = csv.DictWriter(output, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    grouped = {}
    for group in 'ABC':
        selected = [r for r in rows if r['group'] == group]
        grouped[group] = {metric: describe([r[metric] for r in selected]) for metric in (
            'completion_rate', 'execution_seconds', 'browser_actions', 'javascript_evaluations',
            'executor_commands', 'llm_tokens', 'generated', 'distinct_definitions', 'memory_lookup_hits',
            'browser_failed_attempts', 'executor_failures', 'server_line_rate', 'server_branch_rate')}
        attempts = sum(r['reuse_attempts'] for r in selected)
        grouped[group]['reuse'] = dict(attempts=attempts, successes=sum(r['reuse_successes'] for r in selected),
                                       rate=sum(r['reuse_successes'] for r in selected)/attempts if attempts else None)
    pairs = []
    for trial in sorted({r['trial'] for r in rows}):
        trial_rows = {r['group']: r for r in rows if r['trial'] == trial}
        for treatment, control in [('C', 'B'), ('B', 'A')]:
            if treatment not in trial_rows or control not in trial_rows:
                continue
            delta = dict(trial=trial, contrast=treatment+'-'+control)
            for metric in ('completion_rate', 'execution_seconds', 'browser_actions', 'llm_tokens',
                           'server_line_rate', 'server_branch_rate'):
                a, b = trial_rows[treatment][metric], trial_rows[control][metric]
                delta[metric] = a-b if a is not None and b is not None else None
            pairs.append(delta)
    reviews_path = directory.parent/'manual-review.json'
    review = json.loads(reviews_path.read_text()) if reviews_path.exists() else None
    if review:
        for item in review['samples']:
            source = directory/item['source']
            actual = hashlib.sha256(source.read_bytes()).hexdigest()
            if item['source_sha256'] != actual:
                raise ValueError('Review source changed: '+str(source))
    generated_reviews = [r for r in review['samples'] if r.get('generated_definition') is not None] if review else []
    summary = dict(status=manifest.get('status'), run_count=len(runs), groups=grouped,
                   paired_differences=pairs,
                   controls=dict(implementation_unchanged=manifest['implementation_unchanged'],
                       identical_initial_states=len({r['initial_state_sha256'] for r in runs}) == 1,
                       server_line_denominators=sorted({r['coverage']['server']['lines']['total'] for r in runs}),
                       browser_line_denominators=sorted({r['coverage']['browser']['lines']['total'] for r in runs})),
                   review_sample_count=len(review['samples']) if review else 0,
                   po_generation_accuracy=(sum(r['generated_definition_correct'] for r in generated_reviews)/len(generated_reviews)
                                           if generated_reviews else None),
                   warning='Zero attempts/opportunities are undefined accuracy/reuse, not 100% or 0% success. Three paired trials do not establish efficiency improvement.')
    write(directory/'summary.json', summary)
    return summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--input', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(analyze(args.input), indent=2))


if __name__ == '__main__':
    main()
