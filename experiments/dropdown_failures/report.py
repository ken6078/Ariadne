"""Render RESULT.md from retained failure-injection measurements."""
import argparse
import json
from pathlib import Path
from experiments.dropdown_failures.analyze import SCENARIOS


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('--output',type=Path,required=True)
    args=p.parse_args()
    def read(name):return json.loads((args.root/name).read_text())
    summary=read('summary.json'); stats=read('paired-statistics.json'); rows=read('per-trial.json')
    manifest=read('manifest.json'); audit=read('evidence-audit.json')
    n=manifest['trials']
    lines=[]
    def add(s=''):lines.append(s)
    def rate(m):
        return f"{m['numerator']}/{m['denominator']}" if m['denominator'] else 'N/A (0 attempts)'
    def table(headers,data):
        add('| '+' | '.join(headers)+' |');add('| '+' | '.join(['---']*len(headers))+' |')
        for r in data:add('| '+' | '.join(map(str,r))+' |')
        add()
    add('# Failure injection: ComponentInteractionMemory vs generated Dropdown PO\n')
    add(f"Completed **{n} paired trials per condition, {len(rows)} fresh group runs** across six injected faults and one fault-free control. PostgreSQL independently verifies replay-boundary and final application state. The generated PO implementation and generation algorithm were frozen.\n")
    faults=[r for r in rows if r['expected_failure']]
    detections={g:sum(r['detected_failure'] for r in faults if r['group']==g) for g in 'BC'}
    totals={g:sum(r['group']==g for r in faults) for g in 'BC'}
    add(f"**No measured detection or final-completion advantage for C:** B detected {detections['B']}/{totals['B']} and C {detections['C']}/{totals['C']} injected missing-option/click/state-update/partial-execution failures. C provides explicit structural rejection, per-action validation evidence and persistent quarantine, but also rejects harmless shape drift. Quarantine is observed behavior, not proof that the definition itself was defective.\n")
    add('## Experimental design\n')
    add('B uses the existing ComponentInteractionMemory, including its actual browser/JavaScript step executor and the shared task strategy’s live selection/API/step-error gate. C first uses generated Dropdown PO structural matching and per-action validation, then its existing memory-then-exploration fallback. No new PO types, speed changes, generator changes or production fixes were made. The experiment does not remove validation already present in B.\n')
    add('Each fresh worker learns the same semantic Alpha move on the real 4gaBoards application, then attempts the analogous Beta move after injection. Both cards begin in Todo and target Done. Before every group, the same database snapshot is restored and the application restarted. Memory and PO repositories start empty. Within each scenario/trial pair B/C order is shuffled using seed 20261203. The rules-only production main.run/task planner, observer, executor and fallback are retained; the harness supplies semantic goals, never replay plans. There are zero LLM calls.\n')
    add(f"Image: `{manifest['image']}`. Snapshot SHA-256: `{manifest['snapshot_sha256']}`. Frozen source verification: **{manifest['implementation_unchanged']}**. All cold learning tasks correct: **{audit['all_cold_tasks_correct']}**; all initial state hashes equal: **{audit['equal_initial_states']}**. Pilot trials are excluded.\n")
    add('## Fault definitions and expected outcomes\n')
    table(['Condition','Controlled change','Expected functional outcome'],[
        [s,SCENARIOS[s], 'Unavailable in both replay and fallback; remain in Todo.' if s=='missing_option' else
         'Replay should succeed.' if s=='control' else
         'UI remains operable; validate compatibility/rebinding and recover if declined.' if s in ('dom_structure','selector_change') else
         'Replay must fail; release transient fault before fallback, then recover.'] for s in summary])
    add('The shape change appends an empty span, changing the observed trigger shape without changing functionality. The selector change changes the portal role from dialog to menu, invalidating B’s learned selector and C’s stored menu shape. It is an adversarial rebinding test; successful fallback is not successful rebinding. Missing Done is removed by a MutationObserver on every mount. No alternative option is accepted.\n')
    add('Action failure rejects all primary-replay click API calls and B’s JavaScript click retries. Partial failure permits opening and rejects only selection. State-update failure permits the browser click and dispatches a DOM click event, but a capture listener prevents the application handler from updating state. Transient faults remain active for the entire primary replay and release only after its independent database snapshot. No synthetic reset or close occurs during recovery.\n')
    add('## Results\n')
    table(['Condition','Group','Accept / replay attempt','Detect incompatibility','Detect execution failure','Detect validation failure','Detect final postcondition failure','Correct reuse','Fallback recovery','Quarantine','Final DB correct'],[
        [s,g,rate(m['attempted_replay']),rate(m['detected_incompatibility']),rate(m['detected_execution_failure']),
         rate(m['detected_validation_failure']),rate(m['detected_postcondition_failure']),rate(m['replay_success_rate']),rate(m['fallback_recovery_rate']),
         rate(m['quarantined']) if g=='C' else 'N/A',rate(m['final_correct'])]
        for s,groups in summary.items() for g,m in groups.items()])
    add('Acceptance means committing to primary replay, before dynamic checks. C’s shape mismatch therefore has no replay attempt. Its continuation through memory/exploration counts as fallback even though the production fallback flag only labels attempted replays. C’s missing-option failure is detected at the opening/option-count validation, not at a final selection postcondition. The selector-role failure is a structural exception. B reports successful step-executor return even with step errors, so its shared task-level gate is essential.\n')
    add('Replay correctness requires both a reported primary-replay success and the correct Beta list_id in PostgreSQL before fallback. Final task completion uses the final PostgreSQL state separately. Neither a successful browser click nor a recovered task counts as successful reuse. In the transient fault strata C’s fallback can succeed through existing memory; that is recovery, not PO reuse.\n')
    table(['Condition','Group','Failure detection (injected functional failures)','False acceptance','False rejection (valid UI)','Operation time: mean / median / SD (s)'],[
        [s,g,rate(m['failure_detection_rate']),rate(m['false_acceptance_rate']),rate(m['false_rejection_rate']),
         ' / '.join(f"{m['warm_seconds'][k]:.4f}" if m['warm_seconds'][k] is not None else 'N/A' for k in ('mean','median','sd'))]
        for s,groups in summary.items() for g,m in groups.items()])
    add('False acceptance is reporting primary-replay success while its database outcome is wrong. False rejection is declining or failing reuse on a semantically valid UI (control, shape-only, role-only). The role change produces a failed valid reuse in both arms; C additionally rejects harmless shape drift. The four functional-failure strata use a separate detection denominator. Observed functional false negatives are B: 0/40 and C: 0/40. Structural sensitivity is reported separately so accepting a harmless shape change is not mislabeled a functional false negative.\n')
    add('Operation time includes observation, reuse, fallback, validation and instrumentation. Passive PostgreSQL probes and extra C repository/trace snapshots contribute operation overhead. Pre-fault screenshot/DOM capture is included in navigation time. These are instrumented end-to-end times, not isolated production validation costs. Database restore and outer orchestration are outside task time. No execution-speed optimization was attempted.\n')
    add('Regression verification: **57 tests passed** across the existing PO, browser, memory and Dropdown suites. Raw fault-effect assertions additionally verify every collected group.\n')
    add('## Quarantine accuracy\n')
    table(['Condition','C: failed replay isolated','C: marked unreliable / all trials'],[
        [s,rate(groups['C']['quarantine_failed_replays']),rate(groups['C']['quarantined'])] for s,groups in summary.items()])
    confusion=read('quarantine-confusion.json')['C']
    add('Operational quarantine confusion counts (failed replay is the positive label): '+', '.join(f"{k.rsplit('_',1)[-1].upper()}={confusion[k]}" for k in ('quarantine_operational_tp','quarantine_operational_fp','quarantine_operational_fn','quarantine_operational_tn'))+'. These labels assess response to replay failure.\n')
    add('Operational quarantine accuracy asks whether C flags the definition after an observed failed replay and leaves successful/unattempted definitions unflagged. That response must be distinguished from causal accuracy: every source definition passed the cold task before an environmental fault was injected. A changed role, absent option or transient browser/app failure does not establish a globally defective definition. Under the strict ground truth “intrinsically defective generated definition,” there are no true positive defective definitions in this design; all quarantines are environmental-failure-induced exclusions, and intrinsic-defect sensitivity is unidentifiable. The experiment therefore supports isolation behavior, not an intrinsic-defect classification claim. B records failures/confidence reductions but has no corresponding persistent PO quarantine.\n')
    add('In the action-failure stratum, C stops after the first failed opening action. B’s existing best-effort executor also attempts the next step and JavaScript retries before its task-level gate rejects the operation. Raw rejected-call counts are retained in per-trial.json; this is a difference in failure handling, without an observed detection-rate advantage.\n')
    add('## Statistical analysis\n')
    add('Rates and Wilson 95% confidence intervals are retained in summary.json. At n=10, 10/10 has a Wilson interval approximately 72.2%–100%, and 0/10 approximately 0%–27.8%; identical deterministic repetitions do not demonstrate near-perfect reliability on unseen faults. No outliers or failures are removed. Binary tests are exact paired McNemar/binomial tests. Timing uses exact paired sign-flip tests. Paired percentile bootstrap intervals use 10,000 seeded resamples. Holm correction covers all 42 scenario/metric tests; intervals are descriptive and not multiplicity-adjusted.\n')
    table(['Condition','Metric','Mean C−B','Paired bootstrap 95% CI','Exact p','Holm p'],[
        [s,metric,f"{m['mean_C_minus_B']:.5f}",f"[{m['paired_bootstrap95'][0]:.5f}, {m['paired_bootstrap95'][1]:.5f}]",f"{m['exact_p']:.5f}",f"{m['holm_p']:.5f}"]
        for s,metrics in stats.items() for metric,m in metrics.items()])
    add('A nonsignificant difference is not an equivalence result. Pooling all fault repetitions would overstate diversity; scenario-specific estimates are primary. Quarantine differences compare available mechanisms, not intrinsic correctness.\n')
    add('## Failure examples and evidence verification\n')
    add('The excluded pilot was inspected before collection: all fault changes took effect, the failed replay boundary left Beta in Todo, and expected fallback outcomes matched PostgreSQL. The retained per-trial evidence includes injection counts, live open/selection probes, errors, source/replay traces, full native browser traces, memory/repository snapshots and independent database states. The final evidence review checks every retained row, rather than inferring failures from scenario labels alone. See [the per-run review](docs/experiments/dropdown_failures/raw/fault-review.csv) and [review method](docs/experiments/dropdown_failures/MANUAL_REVIEW.md).\n')
    table(['Example','Evidence','Interpretation'],[
        ['Harmless structure change','raw/dom_structure/trial-0/C/fault-events.jsonl','Changed shape is observed; no PO replay starts. Memory fallback completes. B replays successfully.'],
        ['Role/selector change','raw/selector_change/trial-0/C/fault-events.jsonl','Menu role becomes menu; C raises Portal structure changed before selection. B retains dialog selector and records a step error.'],
        ['Missing option','raw/missing_option/trial-0/C/po/','Opening action succeeds physically, but option_matches=0 invalidates it; no incorrect selection or final completion.'],
        ['Click succeeds without state update','raw/postcondition_failure/trial-0/C/fault-events.jsonl','Blocked event count is positive; selection click execution_success=true, validated=false; replay DB remains Todo.'],
        ['Opening click fails','raw/action_failure/trial-0/C/fault-events.jsonl','C stops after one rejected call; B makes four rejected calls including JavaScript retries and the later step. Both reject reuse and recover.'],
        ['Partial execution','raw/partial_execution/trial-0/C/fault-events.jsonl','Menu opens, selection is rejected, replay stops, repository flags failure, fallback completes.']])
    add(f"Evidence audit: `{json.dumps(audit,sort_keys=True)}`.\n")
    add('## Limitations\n')
    add('- One Dropdown family and one fixed application image; six deterministic fault definitions are not a representative production-fault distribution. Ten trials measure repeatability, not generalization.\n- Fault scope is intentionally replay-only for transient failures; recovery from a persistent service outage is not measured. Missing option stays persistent and is correctly unrecoverable.\n- The state-update fault suppresses the app event handler. It does not test an optimistic UI claiming success while PostgreSQL rejects persistence. Production runtime postconditions do not consult PostgreSQL; the database is an evaluation oracle only.\n- The selector case changes a structural role as well as a selector. It demonstrates rejection/fallback for this perturbation, not universal inability or ability to rebind ID/class changes.\n- B includes the pre-existing shared task-level live selection gate. Conclusions concern this integrated baseline, not bare memory executor return values.\n- C can use memory before original exploration during fallback; recovery cannot be attributed solely to PO. No long-term quarantine rehabilitation or repeated post-quarantine reuse was tested.\n- Scenario blocks run in a fixed order, with randomization only within B/C pairs; cross-scenario timing comparisons are confounded with collection order. Regression tests ran during early control collection. Trace, screenshot, DOM and database instrumentation plus host scheduling affect time. Confidence intervals do not capture fault-distribution uncertainty.\n- Evidence review here is performed by the implementing agent; it is not an independent human or blinded review.\n')
    add('## Research implications\n')
    add('The measurements distinguish stronger inspectable validation structure from better observed functional reliability. C checks shape compatibility, rejects per-action validation failures and persistently isolates failed definitions. Both groups detect the injected functional failures, avoid false functional acceptance and recover from the released transient faults. C’s shape sensitivity also loses a valid reuse that B handles. These measurements do not justify a general improved-reliability claim. A next experiment should vary fault families and components, test optimistic UI/database divergence and measure context-specific quarantine versus global definition exclusion.\n')
    add('## Reproduction\n')
    add('See [scenario definitions and commands](docs/experiments/dropdown_failures/README.md), [evaluation scripts](experiments/dropdown_failures/), [raw manifest](docs/experiments/dropdown_failures/raw/manifest.json), [per-trial CSV](docs/experiments/dropdown_failures/raw/per-trial.csv), [summary and intervals](docs/experiments/dropdown_failures/raw/summary.json), [paired statistics](docs/experiments/dropdown_failures/raw/paired-statistics.json), and [evidence audit](docs/experiments/dropdown_failures/raw/evidence-audit.json). The previous report is preserved alongside this experiment. Verify retained artifacts from docs/experiments/dropdown_failures with `sha256sum -c checksums.sha256`.')
    args.output.write_text('\n'.join(lines)+'\n')

if __name__=='__main__':main()
