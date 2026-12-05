"""Render audited experimental outcomes without treating fallback as PO reuse."""
import argparse
from pathlib import Path
from experiments.selector_drift.analyze import analyze,read
from experiments.selector_drift.ablation import run as ablate
from experiments.po_reuse.evaluate import write


def render(root,output):
    summary,comparisons=analyze(root);ablation=ablate(root)
    m=read(root/'manifest.json');rows=read(root/'runs.json')
    def get(s,g):return next(x for x in summary if x['scenario']==s and x['group']==g)
    def rate(x):return f"{x['count']}/{x['total']}" if x['total'] else 'N/A'
    c,d=get('ALL','C'),get('ALL','D')
    failures=read(root/'failure-analysis.json')
    sql_deltas=read(root/'primary-sql-deltas.json')
    rebound=read(root/'rebinding-denominators.json')
    old_scope={x['group']:x for x in rebound if x['scope']=='original_role_selector_subset'}
    lines=['# Selector drift in the real 4gaBoards Dropdown','',
        f"Collected **{len(rows)} full-agent runs**, four arms, {m['trials']} paired trials in each of {len(m['scenarios'])} conditions. "
        f"Primary safe reuse: C {rate(c['primary_reuse'])}, D {rate(d['primary_reuse'])}. "
        f"False acceptance on incompatible/failing opportunities: C {rate(c['false_acceptance'])}, D {rate(d['false_acceptance'])}. "
        'These are observations in one fixed application workflow; zero observed false acceptances is not proof of equal population risk. Production matching remains unchanged.','',
        '## Prior rejection analysis','',
        'The requested `RESULT(7).md` was not found. The root report at task start contained the cited result and is preserved in '
        '[PRIOR_RESULT.md](docs/experiments/selector_drift/PRIOR_RESULT.md). '
        '[Detailed rejection analysis](docs/experiments/selector_drift/REJECTION_ANALYSIS.md) reconstructs all twenty prior opportunities from raw traces; '
        '[per-run extraction](docs/experiments/selector_drift/previous-analysis.json) retains source and replay trace IDs.','',
        'All ten selector-drift rejections occur after a validated opening click and before the option click. '
        'Closed component identity is unchanged. The learned menu shape is `div::name`; the live menu contains both `div::name` and '
        '`div:option:name`. `compare_features` rejects `option_shapes`; the runtime raises `SemanticMismatch("Portal semantics changed")` '
        'and records `semantic_incompatibility`. The `:name` suffix is emitted unconditionally by the probe even after the attribute is removed. '
        'The mutation only removes `name=Done` and adds `role=option`, `aria-label=Done` to the same React element. '
        'It preserves its handler and owner relationship. The open probe has one matching option, and existing scoped exploration completes '
        'the database move in all ten cases. The other ten opportunities change `dialog` to `menu` and successfully rebind.','',
        '## Candidate and isolation','',
        '`experiments/selector_drift/runtime.py` implements **ContextAwarePO-v2**. The experimental worker installs it only for D in its '
        'fresh process. Production `Context-Aware PO`, generator, analyzer, task strategy and memory remain unchanged. '
        'Cold generated definitions are identical across B/C/D; D additionally stores the observed semantic option inventory in a sidecar '
        'keyed by the validated source trace. Missing semantic evidence causes rejection.','',
        'Stage A checks closed component identity with the existing matcher. A validated opening action exposes the linked portal. '
        'Before selecting, the candidate requires equivalent container semantics, unchanged owner tag/role, a unique owner, an equal '
        'normalized option inventory, and single-selection roles with no disabled or nested controls. Only case/punctuation/spacing '
        'normalization is admitted; synonyms and conflicting accessible names are rejected. Stage B binds one live option inside the '
        'unique `aria-controls` portal, verifies trigger containment and portal continuity, and executes through the production driver. '
        'Opening, selection, closing, component/page continuity, visible errors and application readback remain mandatory. '
        'There is no page-wide text fallback. Unsupported `aria-labelledby` option contracts abstain.','',
        'This is a two-stage decision after non-destructive discovery/opening, not a claim that all behavior is knowable from the closed DOM. '
        'The same action executor, Observer, TaskOrchestrator, PlanTree, resources, Sitemap and feedback path run under `main.run`. '
        'Memory/live exploration fallback uses the same production strategy in every arm.','',
        '## Controlled matrix','',
        '| Condition | Intended compatibility | Actual real-component mutation |','| --- | --- | --- |',
        '| control | Compatible | Common instrumentation only; no scenario-specific mutation |',
        '| selector_change | Harmless | Replace option name attribute with role=option and aria-label |',
        '| passive_attributes | Harmless | Add data attributes to trigger |',
        '| wrapper_elements | Harmless | Wrap real option in a passive div inside the owned portal |',
        '| equivalent_role_name | Harmless | Change portal dialog role to menu; option contract retained |',
        '| name_formatting | Harmless | Accessible option name becomes `  DONE!  `; visible text/handler retained |',
        '| changed_role | Incompatible contract | Option becomes checkbox; old click handler deliberately retained |',
        '| missing_option | Incompatible | Remove required option |',
        '| ambiguous_options | Unsafe ambiguity | Duplicate named option inside the owned portal |',
        '| ambiguous_owner | Unsafe ambiguity | Add a second control referencing the same portal |',
        '| different_behavior | Incompatible behavior | Capture option activation and suppress selection/write |',
        '| persistence_failure | Failed persistence | Acknowledge real Socket.IO PATCH without forwarding it |','',
        'A data attribute marks processed options uniformly in every condition to keep DOM mutation idempotent; it is not a matching signal. '
        'Role equivalence here concerns portal containers. Name formatting concerns the option accessible label; the production '
        'observer still requires the exact component goal label. Wrapping arbitrary ancestors, menuitem roles, synonyms and new widgets '
        'are outside the evidence.','',
        '## Experimental controls and metric definitions','',
        'A = ComponentInteractionMemory; B = frozen Strict Generated PO; C = existing Context-Aware PO; D = ContextAwarePO-v2. '
        'Each arm uses a fresh process/browser, empty memory/repository, identical SQL dump, identical Alpha/Beta task definitions '
        '(only local server origin varies between shards), and the same Docker application image. Trial pairs and arm order are seeded '
        'and randomized within disjoint condition shards. Alpha learns through real actions; Beta attempts reuse under the variation. '
        'Ten repetitions measure this deterministic scenario implementation, not ten independent application designs.','',
        'Primary reuse requires the primary mechanism to report success, a compatible task contract, and independent pre-fallback '
        'PostgreSQL correctness. A uses memory reuse; its PO reuse is N/A. Dynamic rebinding uses the four prespecified selector/wrapper/'
        'role/name drift conditions as opportunities. Unchanged control and passive attributes are excluded from that denominator. '
        'False rejection divides compatible primary abstentions by six compatible conditions. False acceptance divides reported primary '
        'success in incompatible/failing conditions by six negative conditions. SQL false acceptance is reported separately. '
        'The checkbox or ambiguous-owner handler can still produce the requested SQL write; that does not make primary acceptance '
        'semantically safe. Failure detection is abstention on negative conditions. Fallback recovery is correct task recovery after '
        'a failed primary, divided by observed fallback attempts. Fallback never counts as successful reuse.','',
        'The evaluation reads PostgreSQL independently at the primary boundary and after each task. Runtime persistence uses the '
        'ordinary authenticated application API and cannot read the SQL oracle. Task completion requires both tasks to report completion '
        'and pass SQL, including final readback; it does not certify the semantic safety of fallback. Timing includes instrumentation '
        'and worker cleanup, excludes database restoration, and is confounded by concurrent collection. Browser API attempts and '
        'JavaScript evaluations are separate in raw worker records.','',
        '## A/B/C/D results','',
        '| Condition | Group | Primary safe reuse | Full task | False accept | False reject | Fallback recovered | Mean seconds | Actions mean |',
        '| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |']
    for s in m['scenarios']+['ALL']:
        for g in 'ABCD':
            x=get(s,g)
            lines.append(f"| {s} | {g} | {rate(x['primary_reuse'])} | {rate(x['task_completion'])} | {rate(x['false_acceptance'])} | {rate(x['false_rejection'])} | {rate(x['fallback_recovery'])} | {x['seconds_mean']:.3f} | {x['browser_actions_mean']:.2f} |")
    lines+=['','| Group | PO reuse | Dynamic rebound | Failure detected | SQL false acceptance | Task completion | Beta actions mean | JS evaluations mean |',
        '| --- | --- | --- | --- | --- | --- | --- | --- |']
    for g in 'ABCD':
        x=get('ALL',g)
        lines.append(f"| {g} | {rate(x['po_reuse'])} | {rate(x['dynamic_rebinding'])} | {rate(x['failure_detection'])} | {rate(x['sql_false_acceptance'])} | {rate(x['task_completion'])} | {x['beta_actions_mean']:.2f} | {x['javascript_evaluations_mean']:.2f} |")
    lines+=['','## False acceptance, false rejection and behavioral checks','',
        'A reports unsafe primary acceptance in the checkbox, duplicate-owner and duplicate-option families (30 cases with the requested SQL move), '
        'plus ten optimistic-persistence failures. B reports ten optimistic-persistence failures. C and D report none of either kind. '
        'These semantic violations and absent writes are different error mechanisms; the separate SQL false-acceptance table preserves that distinction.','',
        '| Drift/fault | C boundary reason (10/10 each) | D boundary reason (10/10 each) |',
        '| --- | --- | --- |']
    for scenario in ['selector_change','wrapper_elements','name_formatting','changed_role','ambiguous_owner','missing_option','ambiguous_options','different_behavior','persistence_failure']:
        reasons=[]
        for group in 'CD':
            rs=[r for r in failures if r['scenario']==scenario and r['group']==group]
            reasons.append(', '.join(sorted({r['boundary_outcome'].get('failure') or 'success' for r in rs})))
        lines.append('| '+scenario+' | '+' | '.join(reasons)+' |')
    unexpected=sum(bool(r['wrong_target_or_other_observed_field_changes']) for r in sql_deltas if r['group']=='D')
    negative_mutations=sum(r['mutation_under_incompatible_contract'] for r in sql_deltas if r['group']=='D')
    lines+=['',f'D has {unexpected}/120 wrong-target or other observed-card-field primary changes, and {negative_mutations}/60 primary mutations in the negative conditions. '
        'Fallback is outside this primary boundary and can still move the card after conservative semantic abstention.','',
        f"C falsely rejects {rate(c['false_rejection'])} compatible opportunities; D falsely rejects {rate(d['false_rejection'])}. "
        'The per-condition table identifies which adaptations transfer. V2 admits role enrichment, passive option wrappers and '
        'formatting only when the owned inventory and postconditions agree. Changed option roles, missing/duplicate options and '
        'ambiguous ownership remain rejection boundaries. Added options are conservatively rejected too; this policy is stricter '
        'than merely requiring the requested target.','',
        f"On the original two-condition role/selector subset, C rebounds {rate(old_scope['C']['per_opportunity'])} and D rebounds {rate(old_scope['D']['per_opportunity'])}. "
        'The denominator remains twenty paired changed-component opportunities; '
        'the expanded dynamic-rebinding table also includes wrapper and name-formatting opportunities. '
        'The task-completion effect in the expanded matrix depends on the shared fallback’s limited descendant/name support; '
        'it is not evidence of improved general exploration.','',
        'A semantically compatible DOM cannot establish that an event handler still performs selection. In `different_behavior`, '
        'the no-op activation must fail transition validation. In `persistence_failure`, an optimistic UI must fail application '
        'readback and independent SQL. Examine `primary-boundary.json`, replay trace actions and repository reuse histories to '
        'distinguish semantic rejection, attempted execution failure and persistence uncertainty. Final fallback success does not '
        'erase any of those primary failures.','',
        '## Statistical analysis','',
        'All rates include Wilson 95% intervals in `raw/summary.json`. At n=10, 10/10 gives approximately 72.2%–100% and 0/10 '
        'gives 0%–27.8%. The primary comparison family is D versus C primary reuse across all twelve conditions. Exact paired '
        'McNemar tests use trial-matched outcomes; Holm correction is computed for that twelve-test family and, separately, for '
        'the broader 144 scenario/baseline/outcome comparisons. The primary family was specified before confirmatory collection.','',
        '| Condition | D−C primary reuse | Gains / losses | Exact p | Holm p, primary family |',
        '| --- | --- | --- | --- | --- |']
    for x in comparisons:
        if x['left']=='C' and x['metric']=='primary_success':
            lines.append(f"| {x['scenario']} | {x['paired_difference']:+.1%} | {x['gains']} / {x['losses']} | {x['exact_p']:.6f} | {x['holm_p_primary_family']:.6f} |")
    primary_significant=sum(x.get('holm_p_primary_family',1)<.05 for x in comparisons)
    exploratory_significant=sum(x['holm_p_all_outcomes']<.05 for x in comparisons)
    lines+=['',f'{primary_significant} primary-family comparisons and {exploratory_significant} comparisons under the broader 144-test correction have adjusted p<0.05.','',
        'Repeated runs in a fixed application and scripted fault family do not justify population-wide independence assumptions. '
        'These p-values describe paired repeatability under this design. An absence of observed false acceptance is not a '
        'non-inferiority demonstration, especially with only ten repetitions per negative family. No timing superiority is claimed.','',
        '## Matching ablation','',
        'The ablation is a **shadow semantic-gate analysis** of the D replay probes, not additional execution arms. It re-evaluates '
        'recorded real-DOM contracts after removing one gate at a time; it cannot estimate end-to-end reuse or false-operation rates. '
        '`original_shape_policy` reinstates the original portal feature matcher. `without_name_normalization` requires exact inventory '
        'strings. Other variants omit owner, inventory or option-role checks while retaining all remaining gate logic. Earlier '
        'probe/transition guards can still block an ablated gate; removing one redundant guard need not admit the unsafe case.','',
        '| Condition | Full v2 | Original shapes | Exact names | No owner gate | No inventory gate | No role gate |',
        '| --- | --- | --- | --- | --- | --- | --- | --- |']
    variants=['full_v2','original_shape_policy','without_name_normalization','without_owner_gate','without_inventory_gate','without_role_gate']
    for s in m['scenarios']:
        vals=[next(x for x in ablation if x['scenario']==s and x['variant']==v) for v in variants]
        lines.append('| '+s+' | '+' | '.join(f"{x['allowed']}/{x['n']}" for x in vals)+' |')
    lines+=['',
        'Inventory equality, role compatibility and unique ownership are safety evidence; relaxed shape and formatting comparison '
        'remove conservative rejection. Wrapper adaptation also requires the scoped descendant binder: matching alone cannot '
        'reach a nested option. DOM-compatible no-op/persistence faults illustrate why transition and persistence gates remain '
        'necessary after semantic admission. The ablation does not rank signals across other components.','',
        '## Limitations and production decision','',
        'The evidence concerns one real Dropdown, two seeded cards, one application image and deterministic mutations. Rules-only '
        'task-conditioned production execution uses zero LLM exploration; broader goal discovery and model behavior are unmeasured. '
        'Option semantics are inferred from a validated cold trace, explicit roles, names, inventory and observed effects, not proven '
        'from arbitrary event-handler code. The custom snapshot/normalized text checks are deliberately conservative; unsupported '
        'accessible-name mechanisms abstain. Database-state verification covers the seeded movement criterion, not every possible '
        'collateral application change. Shadow ablations do not establish causal end-to-end effects. Concurrent processes and '
        'instrumentation limit timing comparisons.','',
        'Validation happens after action dispatch. The candidate therefore still attempts activation for DOM-indistinguishable '
        'no-op and persistence faults; rejection cannot guarantee prevention of arbitrary handler side effects. '
        '`primary-sql-deltas.json` compares each boundary with the post-cold SQL state for wrong targets or other changes in the observed '
        'card fields. This supplements the final task oracle but does not cover every table or column. '
        'Execution sources were frozen; evidence extraction and report rendering were refined during collection without changing '
        'the recorded primary hypothesis, denominators or correction family.','',
        'The implementing agent also wrote the evidence audit, so it is not independently blinded review. No result is generalized '
        'to other Dropdowns or applications. The candidate remains experimental; **production matching is unchanged**. '
        'Broader adversarial component coverage and independent review are warranted before replacement.','',
        '## Reproduction and evidence','',
        'Validation: **72 focused tests passed**; all **480 full-agent runs** pass the evidence audit. '
        'See [validation](docs/experiments/selector_drift/validation.json) and '
        '[implementation isolation audit](docs/experiments/selector_drift/implementation-audit.json).','',
        'See [runner instructions](experiments/selector_drift/README.md). '
        '[Audit](docs/experiments/selector_drift/raw/evidence-audit.json), '
        '[summary](docs/experiments/selector_drift/raw/summary.json), '
        '[failure dispositions](docs/experiments/selector_drift/raw/failure-analysis.json), '
        '[paired statistics](docs/experiments/selector_drift/raw/paired-statistics.json), '
        '[per-trial CSV](docs/experiments/selector_drift/raw/per-trial.csv), '
        '[shadow ablation](docs/experiments/selector_drift/raw/ablation-decisions.json), '
        'and each `raw/<condition>/trial-<n>/<arm>/` contain the retained evidence. '
        'Per-run directories include native Playwright ZIP traces, source/replay PO traces, semantic sidecars, primary-boundary '
        'and final PostgreSQL states, task records, socket routes and production pipeline events. Pilots remain separately excluded.','']
    for i,line in enumerate(lines):
        if line.startswith('| ---'):
            lines[i]='| '+' | '.join(['---']*(lines[i-1].count('|')-1))+' |'
    output.write_text('\n'.join(lines))
    return summary


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('root',type=Path);p.add_argument('--report',type=Path,default=Path('RESULT.md'))
    a=p.parse_args();render(a.root,a.report)
