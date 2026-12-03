"""Derive mechanism outcomes from raw traces and independent PostgreSQL evidence."""
import argparse
import csv
import hashlib
import json
import math
import random
import statistics
from pathlib import Path
from experiments.po_reuse.evaluate import write

SCENARIOS = dict(
    control='No fault; valid replay should complete.',
    dom_structure='Append an empty span to the trigger: changed closed shape, still operable.',
    selector_change='Change the mounted portal role from dialog to menu: old selector invalid, live binding possible.',
    missing_option='Remove Done whenever a portal mounts; task remains unavailable during fallback.',
    action_failure='Reject replay click APIs and memory JS click retries; release before fallback.',
    postcondition_failure='Dispatch selection click but cancel propagation to application handler during replay; release before fallback.',
    partial_execution='Open normally, reject replay selection click APIs and JS retries; release before fallback.',
)


def read(path):
    return json.loads(path.read_text())


def ratio(rows, key, denominator=None):
    subset = [r for r in rows if denominator is None or r[denominator]]
    successes = sum(bool(r[key]) for r in subset)
    n = len(subset)
    # Wilson intervals are finite at 0/n and n/n; descriptive, no independence claim across scenarios.
    if not n:
        return dict(numerator=0, denominator=0, rate=None, wilson95=None)
    z = 1.959963984540054
    p = successes/n
    middle = (p+z*z/(2*n))/(1+z*z/n)
    half = z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/(1+z*z/n)
    return dict(numerator=successes, denominator=n, rate=p, wilson95=[max(0,middle-half),min(1,middle+half)])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('root', type=Path)
    args = p.parse_args()
    root = args.root.resolve()
    runs = read(root/'runs.json')
    spec = read(root/'seed.json')
    target = next(t['target_list_id'] for t in spec['tasks'] if t['id']=='dropdown-Beta')
    card = spec['cards'][1]
    def correct(db):
        return any(c['id']==card and c['list_id']==target for c in db['cards'])
    rows = []
    for run in runs:
        d = root/run['scenario']/f"trial-{run['trial']}"/run['group']
        events = [json.loads(line) for line in (d/'fault-events.jsonl').read_text().splitlines()]
        ends = [e for e in events if e['kind']=='reuse_end']
        boundaries = [e for e in events if e['kind']=='reuse_boundary']
        end = ends[0] if ends else {}
        boundary = boundaries[0] if boundaries else {}
        warm = read(d/'Beta-task.json')
        repo = read(d/'Beta-repository.json')
        learned = read(d/'learned-before-fault.json')['repository']
        initial_ids = list(learned)
        quarantined = any(repo.get(i, {}).get('unreliable', False) for i in initial_ids)
        scenario = run['scenario']
        group = run['group']
        attempts = bool(ends)
        accepted = attempts or bool(group=='B' and warm['provenance']['memory_attempted'])
        reported = bool(end.get('reported_success'))
        replay_db = correct(boundary['database']) if boundary else False
        replay_correct = reported and replay_db
        trace = end.get('trace', {})
        actions = trace.get('actions', [])
        failed_api = bool(end.get('step_errors')) or any(not a['execution_success'] for a in actions)
        validation_failure = any(a['execution_success'] and not a['validated'] for a in actions)
        postfailure = any(a['execution_success'] and not a['validated'] and a.get('binding',{}).get('kind')=='option' for a in actions) or (
            group=='B' and attempts and not failed_api and not reported)
        rejected = attempts and not reported
        incompatible = bool(group=='C' and (not attempts or 'Portal structure changed' in end.get('error','')))
        fallback = bool(warm['provenance']['memory_fallback'] or (warm.get('po_outcome') or {}).get('fallback') or
                        group=='C' and not replay_correct)
        final_correct = correct(read(d/'final-state.json'))
        changes = (boundary.get('fault') or {}).get('changes', [])
        blocked = (boundary.get('fault') or {}).get('blocked', 0)
        if not boundary:
            changes = next(e['evidence']['fault']['changes'] for e in events if e['kind']=='installed')
        clicks = [e for e in events if e['kind'] in ('click_rejected','js_click_rejected')]
        injected = dict(control=True, dom_structure=bool(changes),
                        selector_change=bool(changes), missing_option=bool(changes),
                        action_failure=bool(clicks), postcondition_failure=blocked>0,
                        partial_execution=bool(clicks))[scenario]
        # Missing option is impossible; the other mutated UIs remain operable.
        valid_replay = scenario in ('control','dom_structure','selector_change')
        # Functional injected failures include selector breakage (reuse may rebind it).
        expected_failure = scenario in ('missing_option','action_failure','postcondition_failure','partial_execution')
        row = dict(scenario=scenario, trial=run['trial'], group=group,
                   accepted_component=accepted, attempted_replay=attempts,
                   detected_incompatibility=incompatible, detected_execution_failure=failed_api,
                   detected_postcondition_failure=postfailure, detected_validation_failure=validation_failure, detected_failure=rejected or incompatible,
                   reported_replay_success=reported, replay_database_correct=replay_db,
                   replay_correct=replay_correct, replay_rejected=rejected,
                   false_acceptance=reported and not replay_db,
                   valid_replay=valid_replay, false_rejection=valid_replay and not replay_correct,
                   expected_failure=expected_failure, false_negative=expected_failure and not (rejected or incompatible),
                   fallback=fallback, fallback_recovered=fallback and final_correct,
                   quarantined=quarantined, failed_replay=attempts and not replay_correct,
                   quarantine_operational_tp=group=='C' and quarantined and attempts and not replay_correct,
                   quarantine_operational_fp=group=='C' and quarantined and (not attempts or replay_correct),
                   quarantine_operational_fn=group=='C' and not quarantined and attempts and not replay_correct,
                   quarantine_operational_tn=group=='C' and not quarantined and (not attempts or replay_correct),
                   quarantine_intrinsic_fp=group=='C' and quarantined,
                   final_correct=final_correct, fault_confirmed=injected,
                   warm_seconds=warm['operation_seconds'], worker_seconds=run['execution_seconds'],
                   boundary_probe=boundary.get('probe'), step_errors=end.get('step_errors', []),
                   replay_error=end.get('error'), fault_changes=changes, blocked_clicks=blocked,
                   rejected_clicks=len(clicks), evidence=str(d.relative_to(root)))
        rows.append(row)
    write(root/'per-trial.json', rows)
    scalar = [k for k in rows[0] if k not in ('boundary_probe','step_errors','fault_changes')]
    with (root/'per-trial.csv').open('w') as stream:
        writer = csv.DictWriter(stream, fieldnames=scalar, extrasaction='ignore')
        writer.writeheader(); writer.writerows(rows)
    summary = {}
    for scenario in dict.fromkeys(r['scenario'] for r in rows):
        summary[scenario] = {}
        for group in 'BC':
            selected = [r for r in rows if r['scenario']==scenario and r['group']==group]
            metrics = {key:ratio(selected, key) for key in (
                'accepted_component','attempted_replay','detected_incompatibility','detected_execution_failure',
                'detected_postcondition_failure','detected_validation_failure','detected_failure','replay_correct','false_acceptance',
                'false_negative','quarantined','final_correct','fault_confirmed')}
            metrics['replay_success_rate'] = ratio(selected,'replay_correct','attempted_replay')
            metrics['false_acceptance_rate'] = ratio(selected,'false_acceptance','expected_failure')
            metrics['failure_detection_rate'] = ratio(selected,'detected_failure','expected_failure')
            metrics['false_rejection_rate'] = ratio(selected,'false_rejection','valid_replay')
            metrics['fallback_recovery_rate'] = ratio(selected,'fallback_recovered','fallback')
            metrics['quarantine_failed_replays'] = ratio(selected,'quarantined','failed_replay')
            vals = [r['warm_seconds'] for r in selected]
            metrics['warm_seconds'] = dict(mean=statistics.mean(vals),median=statistics.median(vals),
                                           sd=statistics.stdev(vals) if len(vals)>1 else None)
            summary[scenario][group] = metrics
    write(root/'summary.json', summary)
    stats = {}
    rng = random.Random(20261203)
    for scenario in summary:
        b = sorted([r for r in rows if r['scenario']==scenario and r['group']=='B'],key=lambda r:r['trial'])
        c = sorted([r for r in rows if r['scenario']==scenario and r['group']=='C'],key=lambda r:r['trial'])
        paired = {}
        for metric in ('detected_failure','replay_correct','final_correct','false_acceptance','quarantined','warm_seconds'):
            differences = [float(y[metric])-float(x[metric]) for x,y in zip(b,c)]
            mean = statistics.mean(differences)
            boots = sorted(statistics.mean(rng.choices(differences,k=len(differences))) for _ in range(10000))
            if metric=='warm_seconds':
                extreme = sum(abs(sum(v*(-1 if mask & (1<<i) else 1) for i,v in enumerate(differences))) >= abs(sum(differences))-1e-12
                              for mask in range(2**len(differences)))
                probability = extreme/(2**len(differences))
            else:
                plus = sum(v>0 for v in differences); minus = sum(v<0 for v in differences)
                n = plus+minus
                probability = min(1,2*sum(math.comb(n,i) for i in range(min(plus,minus)+1))/2**n) if n else 1
            paired[metric] = dict(mean_C_minus_B=mean, paired_bootstrap95=[boots[249],boots[9749]], exact_p=probability)
        stats[scenario] = paired
    # Holm across all reported inferential comparisons.
    ordered = sorted([v for x in stats.values() for v in x.values()],key=lambda x:x['exact_p'])
    previous = 0
    for i, result in enumerate(ordered):
        previous = max(previous,min(1,result['exact_p']*(len(ordered)-i)))
        result['holm_p'] = previous
    write(root/'paired-statistics.json', stats)
    audit = dict(runs=len(rows), all_faults_confirmed=all(r['fault_confirmed'] for r in rows),
                 all_cold_tasks_correct=all(all(r['database_verified'][:1]) for r in runs),
                 equal_initial_states=len({r['initial_state_sha256'] for r in runs})==1,
                 all_workers_exit_zero=all(r['exit_code']==0 for r in runs),
                 implementation_unchanged=read(root/'manifest.json')['implementation_unchanged'],
                 expected_final_outcomes=all(r['final_correct']==(r['scenario']!='missing_option') for r in rows),
                 no_false_acceptance=not any(r['false_acceptance'] for r in rows))
    learned_memories = [read(root/r['scenario']/f"trial-{r['trial']}"/r['group']/'Alpha-memory.json') for r in runs]
    audit['same_learned_memory'] = len({json.dumps(m, sort_keys=True) for m in learned_memories}) == 1
    # Compare semantic recipes separately: timestamps or counters are incidental.
    plans = [[e['recipe']['steps'] for e in m.values()] for m in learned_memories]
    audit['same_learned_steps'] = len({json.dumps(m,sort_keys=True) for m in plans}) == 1
    definitions = [e['definition'] for r in runs if r['group']=='C' for e in read(root/r['scenario']/f"trial-{r['trial']}"/r['group']/'learned-before-fault.json')['repository'].values()]
    audit['same_generated_features_and_steps'] = len({json.dumps(dict(features=d['features'],steps=d['steps']),sort_keys=True) for d in definitions})==1
    write(root/'quarantine-confusion.json', {g:{key:sum(r[key] for r in rows if r['group']==g) for key in ('quarantine_operational_tp','quarantine_operational_fp','quarantine_operational_fn','quarantine_operational_tn','quarantine_intrinsic_fp')} for g in 'BC'})
    write(root/'evidence-audit.json',audit)
    print(json.dumps(audit,indent=2))

if __name__=='__main__':
    main()
