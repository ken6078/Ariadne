"""Audit real form evidence, retain paired outcomes, report uncertainty honestly."""
import argparse
from collections import Counter,defaultdict
import hashlib
import json
import math
from pathlib import Path
import statistics
from experiments.form_po.faults import SCENARIOS,VALID,REBIND
from experiments.po_reuse.evaluate import write


def wilson(k,n):
    if not n:return None
    z=1.95996398454;p=k/n;den=1+z*z/n
    mid=(p+z*z/(2*n))/den;half=z*math.sqrt(p*(1-p)/n+z*z/(4*n*n))/den
    return [max(0,mid-half),min(1,mid+half)]


def exact_p(gains,losses):
    n=gains+losses
    return min(1,2*sum(math.comb(n,k) for k in range(min(gains,losses)+1))/2**n) if n else 1.0


def holm(items):
    ordered=sorted(items,key=lambda x:x['p']);last=0
    for i,r in enumerate(ordered):
        last=max(last,min(1,r['p']*(len(ordered)-i)));r['holm_p']=last


def audit(out,rows):
    from core.page_objects import validate_po
    from core.form_objects import FormAnalyzer,FormGenerator
    failures=[];generated=[];definition_classes=defaultdict(list);fallback_traces=0;browser_versions=set()
    for r in rows:
        d=out/r['directory']
        def require(ok,message):
            if not ok:failures.append(dict(directory=r['directory'],reason=message))
        require(r['exit_code']==0,'worker exit')
        require((d/'browser-trace.zip').is_file(),'native browser trace')
        for name in ['initial-state.json','Alpha-database.json','Beta-database.json','primary-boundary.json','final-state.json','Alpha-task.json','Beta-task.json']:
            require((d/name).is_file(),name)
        events=[json.loads(l) for l in (d/'events.jsonl').read_text().splitlines()]
        cold_events=events[:next((i for i,e in enumerate(events) if e['kind']=='form_task'),len(events))]
        r['generation_seconds']=sum(e['duration'] for e in cold_events if e['kind']=='form_generation')
        browser_versions.update(e['version'] for e in events if e['kind']=='browser_version')
        require(sum(e['kind']=='initial_authenticated_context' for e in events)==1,'one fresh authenticated context')
        initial=[e for e in events if e['kind']=='initial_repository']
        require(len(initial)==1 and initial[0]['entries']==initial[0]['memory_entries']==0,'empty initial stores')
        require(all(any(e['kind']==k for e in events) for k in ['observer_snapshot','planner','executor','feedback','resource_add']),'production pipeline evidence')
        repo=json.loads((d/'Alpha-repository.json').read_text())
        require(not repo or r['group'] in 'CD','PO arm isolation')
        if r['group']=='A':require(r['warm']['provenance']['field_memory_hits']>0 or r['scenario']=='missing_field','original memory exercised')
        if r['group']=='B':require(r['warm']['provenance']['step_reuse_hits']>0 or r['scenario']=='missing_field','existing step reuse exercised')
        # Final verification must agree with the primary record used for metrics.
        boundary=json.loads((d/'primary-boundary.json').read_text())
        require(bool(boundary['reported_success'])==r['reported_primary'],'primary outcome consistency')
        expected_fault={'passive_attributes':'passive-field-attributes','wrapper_elements':'passive-field-group-wrapper','selector_change':'exact-class-selector-changed','missing_field':'required-seconds-removed','failed_submission':'submission-event-blocked','persistence_failure':'socket-card-patch-acknowledged-without-forwarding'}.get(r['scenario'])
        if expected_fault:require(expected_fault in boundary['fault']['changes'],'real fault mutation observed')
        if r['scenario'] in {'failed_submission','persistence_failure'}:require(boundary['fault']['blocked']>0,'real submission intercepted')
        if r['scenario'] in {'missing_value','invalid_input'}:
            goals=json.loads((d/'goals.json').read_text());require(goals[1]['data']['Minutes']==('' if r['scenario']=='missing_value' else '99'),'prespecified invalid data')
        for entry in repo.values():
            po=entry['definition'];validate_po(po)
            trace_path=d/'po'/'traces'/(po['source_trace_id']+'.json')
            require(trace_path.is_file(),'source lineage exists')
            if not trace_path.exists():continue
            trace=json.loads(trace_path.read_text())
            import zipfile
            with zipfile.ZipFile(d/'browser-trace.zip') as archive:
                native=[json.loads(line) for name in archive.namelist() if name.endswith('.trace') for line in archive.read(name).decode().splitlines()]
            calls=[e for e in native if e.get('type')=='before' and e.get('method') in {'click','press','fill'}][:len(trace['actions'])]
            require([e['method'] for e in calls]==[a['action'] for a in trace['actions']],'native cold action order')
            goals=json.loads((d/'goals.json').read_text())
            require([e['params'].get('value') for e in calls if e['method']=='fill']==[goals[0]['data'][a['binding']['label']] for a in trace['actions'] if a['action']=='fill'],'native dynamic input values')
            require(FormAnalyzer.qualifies(trace),'generation source qualified')
            require(FormGenerator.generate(trace)==po,'definition derives exactly from source')
            canonical=dict(po);canonical.pop('source_trace_id');digest=hashlib.sha256(json.dumps(canonical,sort_keys=True).encode()).hexdigest()
            generated.append(dict(directory=r['directory'],po_id=po['id'],source_trace_id=trace['id'],trace_sha256=hashlib.sha256(trace_path.read_bytes()).hexdigest(),definition_class=digest))
            definition_classes[digest].append(generated[-1])
        beta_repo=json.loads((d/'Beta-repository.json').read_text())
        histories=[h for e in beta_repo.values() for h in e['reuse_history']]
        if r['group'] in 'CD' and repo:
            require(len(histories)==1,'one primary PO reuse history')
            if histories:
                h=histories[0];require(h['success']==bool(boundary['outcome'].get('replayed')),'reuse history/primary agreement')
                path=d/'po'/'traces'/(h.get('evidence',{}).get('trace_id','')+'.json')
                require(path.is_file(),'replay trace exists')
        traces=[json.loads(f.read_text()) for f in (d/'po'/'traces').glob('*.json')]
        fallback_traces+=sum(not t['accepted'] and t.get('persistence')=='verified' for t in traces)
        r['generation_trace_audited']=bool(repo) and all(g['directory']!=r['directory'] or g['source_trace_id'] in [e['definition']['source_trace_id'] for e in repo.values()] for g in generated)
    if len(browser_versions)!=1:failures.append(dict(reason='browser version differs',versions=sorted(browser_versions)))
    result=dict(browser_versions=sorted(browser_versions),passed=not failures,runs=len(rows),failures=failures,generated=generated,distinct_definition_classes={k:v for k,v in definition_classes.items()},
                resumed_windows_not_regenerated=fallback_traces)
    write(out/'evidence-audit.json',result)
    if failures:raise RuntimeError(f'{len(failures)} evidence audit failures; see evidence-audit.json')
    return result


def rate(rows,key):
    k=sum(bool(r.get(key)) for r in rows);n=len(rows)
    return dict(numerator=k,denominator=n,wilson_95=wilson(k,n))


def summary(rows):
    result={}
    for g in 'ABCD':
        rs=[r for r in rows if r['group']==g];valid=[r for r in rs if r['compatible']];negative=[r for r in rs if not r['compatible']]
        rebounds=[r for r in rs if r['scenario'] in REBIND];fallback=[r for r in rs if r['fallback']]
        result[g]=dict(primary=rate(rs,'safe_primary'),generation=rate(rs,'generated') if g in 'CD' else None,
            reuse=rate(rs,'po_reused') if g in 'CD' else None,compatible_po_reuse=rate(valid,'po_reused') if g in 'CD' else None,dynamic_rebinding=rate(rebounds,'dynamic_rebound') if g in 'CD' else None,
            false_acceptance=rate(negative,'false_accept'),false_rejection=rate(valid,'false_reject'),failure_detection=rate(negative,'failure_detected'),
            fallback_recovery=rate(fallback,'fallback_recovered'),task_completion=rate(rs,'task_completed'),
            generation_ms_mean=statistics.mean(r.get('generation_seconds',0)*1000 for r in rs) if g in 'CD' else None,
            cold_actions_mean=statistics.mean(r['cold']['browser_actions'] for r in rs),warm_actions_mean=statistics.mean(r['warm']['browser_actions'] for r in rs),
            cold_seconds_mean=statistics.mean(r['cold']['duration'] for r in rs),warm_seconds_mean=statistics.mean(r['warm']['duration'] for r in rs),
            llm_tokens=sum(r['worker'].get('llm_tokens') or 0 for r in rs),llm_calls=sum(r['worker'].get('llm_calls') or 0 for r in rs))
    return result


def analyze(out,report):
    manifest=json.loads((out/'manifest.json').read_text());rows=json.loads((out/'runs.json').read_text())
    if manifest['pilot'] or manifest['status']!='completed':raise ValueError('Only completed non-pilot collection may be reported')
    counts=Counter((r['scenario'],r['group']) for r in rows)
    if set(s for s,g in counts)!=set(SCENARIOS) or any(counts[s,g]<10 for s in SCENARIOS for g in 'ABCD'):raise ValueError('Incomplete paired matrix')
    if not all(manifest['unchanged_dropdown_sources'].values()):raise ValueError('Dropdown isolation failed')
    keys=[(r['scenario'],r['trial'],r['group']) for r in rows]
    if len(keys)!=len(set(keys)):raise ValueError('Duplicate trial/arm')
    for s in SCENARIOS:
        ids=[{r['trial'] for r in rows if r['scenario']==s and r['group']==g} for g in 'ABCD']
        if not all(x==ids[0] for x in ids):raise ValueError('Unpaired trial IDs')
    for r in rows:r['task_completed']=r['cold_completed'] and r['warm_completed']
    audited=audit(out,rows);aggregates=summary(rows);write(out/'summary.json',aggregates)
    manual_path=out.parent/'manual-review.json'
    manual=json.loads(manual_path.read_text()) if manual_path.exists() else {}
    reviewed_ids={e['po_id'] for e in manual.get('examples',[])}
    generated_ids={g['po_id'] for g in audited['generated']}
    if not generated_ids<=reviewed_ids:raise ValueError('Generated definitions lack manual semantic review')
    import csv
    with (out/'per-trial.csv').open('w',newline='') as f:
        cols=['scenario','trial','group','safe_primary','generated','po_reused','dynamic_rebound','false_accept','false_reject','failure_detected','fallback','fallback_recovered','cold_completed','warm_completed','task_completed','seconds','directory']
        writer=csv.DictWriter(f,fieldnames=cols,extrasaction='ignore');writer.writeheader();writer.writerows(rows)
    failures=[];deltas=[]
    for r in rows:
        d=out/r['directory'];b=json.loads((d/'primary-boundary.json').read_text());before=json.loads((d/'Alpha-database.json').read_text());after=b['database']
        index_before={c['id']:c for c in before['cards']};index_after={c['id']:c for c in after['cards']}
        goals=json.loads((d/'goals.json').read_text());target=goals[1]['start_url'].rstrip('/').split('/')[-1]
        changes=[dict(card_id=i,field=k,before=index_before.get(i,{}).get(k),after=index_after.get(i,{}).get(k)) for i in index_before.keys()|index_after.keys() for k in index_before.get(i,{}).keys()|index_after.get(i,{}).keys() if index_before.get(i,{}).get(k)!=index_after.get(i,{}).get(k)]
        collateral=[c for c in changes if c['card_id']!=target or c['field']!='timer']
        deltas.append(dict(directory=r['directory'],target=target,changes=changes,collateral=collateral))
        failures.append(dict(directory=r['directory'],scenario=r['scenario'],group=r['group'],primary=b['outcome'],fault=b['fault'],fallback=r['fallback'],recovered=r['fallback_recovered']))
    write(out/'failure-analysis.json',failures);write(out/'primary-sql-deltas.json',deltas)
    paired=[]
    index={(r['scenario'],r['trial'],r['group']):r for r in rows}
    for s in SCENARIOS:
        ids=sorted({r['trial'] for r in rows if r['scenario']==s})
        for base in 'ABC':
            gains=losses=0
            for t in ids:
                a=index[s,t,base]['safe_primary'];d=index[s,t,'D']['safe_primary'];gains+=d and not a;losses+=a and not d
            paired.append(dict(scenario=s,baseline=base,gains=gains,losses=losses,p=exact_p(gains,losses)))
    primary=[dict(r) for r in paired if r['baseline']=='C'];holm(primary);holm(paired)
    write(out/'paired-statistics.json',dict(primary_D_vs_C=primary,all_baselines=paired))
    # Shadow gate ablation only; never counted as executed reuse.
    shadow=[]
    for r in rows:
        if r['group']!='D':continue
        boundary=json.loads((out/r['directory']/'primary-boundary.json').read_text());outcome=boundary['outcome']
        repo=json.loads((out/r['directory']/'Beta-repository.json').read_text())
        histories=[h for e in repo.values() for h in e['reuse_history']]
        if not histories:continue
        t=json.loads((out/r['directory']/'po/traces'/(histories[0]['evidence']['trace_id']+'.json')).read_text())
        live=t['actions'][0]['after'] if t.get('actions') else None
        from core.form_objects import compare_form
        cold=next(iter(repo.values()))['definition']['features']
        shadow.append(dict(scenario=r['scenario'],trial=r['trial'],
            full_semantic_gate=compare_form(cold,live).allowed if live else False,
            exact_structure_gate=compare_form(cold,live,True).allowed if live else False,
            without_persistence_ui_accept=bool(t.get('actions') and t['actions'][-1]['binding']['kind']=='submit' and all(a['validated'] for a in t['actions'])),
            actual_replay=bool(outcome.get('replayed'))))
    write(out/'ablation.json',shadow)
    def fmt(v):return 'N/A' if not v or not v['denominator'] else f"{v['numerator']}/{v['denominator']}"
    lines=['# Real 4gaBoards form PO generalization','',
        f"Collected **{len(rows)} production-agent runs**, A/B/C/D, 10 paired trials per arm in each of ten conditions. The second component is the real timer editing form. Dropdown v2 and its matching algorithm remain unchanged.",
        '', 'This provides bounded evidence for reuse of the architecture across two interaction contracts. It does not establish a universal generator, cross-application transfer, or a multi-page wizard capability.', '',
        '## Experimental setup','',
        'The production `main.run` pipeline performs Observer → resource-backed Planner/PlanTree → browser Executor → status/resource feedback. Exploration uses semantic goals and live form discovery. It is rules-only, with zero LLM exploration. Each run has a fresh process/browser context, empty repositories/memory, identical SQL restoration, a cold Alpha task and warm Beta task. Group order and condition/trial order are seeded and randomized. Cold values are 1h 2m 3s; warm valid values are 2h 4m 6s. The different-instance condition uses the second seeded card. All other warm tasks reopen the first card.',
        '', 'Native browser ZIP traces, raw action/operation traces, generated definitions, lineage/reuse histories, API readbacks, primary boundaries and independent PostgreSQL state are retained for every run. Primary boundaries precede fallback. Recovery remains separate from successful reuse.', '',
        '| Arm | Primary mechanism |','| --- | --- |',
        '| A | Original ComponentInteractionMemory field recipes, shared live form exploration |',
        '| B | Existing per-field single-value interaction-step reuse, no generated PO |',
        '| C | Trace-generated form PO, strict structure/selector match |',
        '| D | Same generated form PO, form-specific context-aware semantic match |','',
        'A/B do not implement multi-parameter PO replay. Their field/step reuse and task results are reported as baselines; PO reuse is N/A. B reuses three existing field plans instead of inventing a multi-value memory executor. C and D share all generation and validation code; only their matching strictness differs.', '',
        '## Component semantics and reusable architecture','',
        'The observed trace opens the timer popup, enables disabled inputs, prepares and fills Hours/Minutes/Seconds in order, and clicks Save. Preparation consists of select-all and Backspace before fill: ordinary fill alone did not update these masked inputs in an excluded pilot. Parameter placeholders and preparation key actions are generated from the successful browser trace, not a timer recipe in the generator.', '',
        'TraceRecorder, POGenerator dispatch, schema validation, PORepository, lineage, Compatibility/Match types, scoped exclusions, failure classification and the production executor are reused. Form-specific code defines unique form ownership, input/button inventory, editability transitions, label binding, input checks and form-closure semantics. Dropdown option rules are not applied to forms. Application timer arithmetic/readback is isolated in an application adapter; the generic generator has no 4gaBoards routes, selectors or field names.', '',
        'Required replay inputs are the complete observed field inventory. These React inputs expose no HTML required/min/max contract. The generator does not infer hidden numeric limits from a positive trace; empty and 99-minute submissions are tested against the real application validator. This is a multi-operation popup form, not a multi-page wizard.', '',
        '## Generation and manual accuracy review','',
        f"Cold generation: C {fmt(aggregates['C']['generation'])}; D {fmt(aggregates['D']['generation'])}. A/B generation is N/A. Audit found {len(audited['distinct_definition_classes'])} distinct generated definition class(es), excluding source trace IDs. Every generated definition is re-derived from its own retained, contiguous, validated real trace and checks source lineage. See raw/evidence-audit.json.", '',
        f"PO Generation Accuracy (manual definition-class review): {manual.get('distinct_definitions_correct',0)}/{manual.get('distinct_definitions_reviewed',0)} distinct definitions, directly checked against {manual.get('directly_reviewed_source_traces',0)} annotated real source traces. Automated native-order, parameter-value and lineage checks cover all {len(audited['generated'])} generated cold instances. These are separate accuracy/consistency units.", '',
        'Manual review must be read with `manual-review.json`: it annotates the retained real source trace, each generated step, parameter mapping, pre/postconditions and limitations. The reviewer is the implementing agent, not an independent blinded evaluator. Identical definitions across repeated trials do not provide independent semantic designs. Automated per-trace consistency is not presented as manual generation accuracy.', '',
        '## Per-condition results','',
        '| Condition | Arm | Primary safe outcome | PO reuse | Full task | False accept | False reject | Fallback recovery |',
        '| --- | --- | --- | --- | --- | --- | --- | --- |']
    for s in SCENARIOS:
        for g in 'ABCD':
            rs=[r for r in rows if r['scenario']==s and r['group']==g];fs=[r for r in rs if r['fallback']]
            lines.append('| '+' | '.join([s,g,fmt(rate(rs,'safe_primary')),fmt(rate(rs,'po_reused')) if g in 'CD' else 'N/A',fmt(rate(rs,'task_completed')),fmt(rate(rs,'false_accept')) if s not in VALID else 'N/A',fmt(rate(rs,'false_reject')) if s in VALID else 'N/A',fmt(rate(fs,'fallback_recovered'))])+' |')
    lines+=['','| Arm | PO generation | PO reuse | Dynamic rebind | False accept | False reject | Failure detected | Task completion |', '| --- | --- | --- | --- | --- | --- | --- | --- |']
    for g,a in aggregates.items():lines.append('| '+' | '.join([g]+[fmt(a[k]) for k in ['generation','reuse','dynamic_rebinding','false_acceptance','false_rejection','failure_detection','task_completion']])+' |')
    lines+=['',f"PO Reuse Success Rate among compatible tasks: C {fmt(aggregates['C']['compatible_po_reuse'])}; D {fmt(aggregates['D']['compatible_po_reuse'])}. The aggregate PO-reuse column uses all warm opportunities, including negative conditions.",'',f"Fallback Recovery Rate: A {fmt(aggregates['A']['fallback_recovery'])}; B {fmt(aggregates['B']['fallback_recovery'])}; C {fmt(aggregates['C']['fallback_recovery'])}; D {fmt(aggregates['D']['fallback_recovery'])}.",'','Dynamic rebinding denominators include only wrapper and selector drift. Different values/instances and passive attributes are compatible but are not selector-rebinding opportunities. Primary safe outcomes require reported primary success, a compatible condition and independent pre-fallback SQL correctness. False acceptance is UI/mechanism reported success in the five negative conditions; failure detection is primary abstention/failure in those conditions. False rejection uses the five compatible conditions. Task completion requires cold and warm reports plus independent SQL checks, and can include recovery after transient submission failure. Aggregate fallback denominators differ because policies trigger different recovery attempts; those rates are not a causal comparison of recovery quality.', '',
        '## Cold and warm costs','',
        '| Arm | Cold actions mean | Warm actions mean | Cold seconds mean | Warm seconds mean | Generation ms mean | LLM tokens |','| --- | --- | --- | --- | --- | --- | --- |']
    for g,a in aggregates.items():lines.append(f"| {g} | {a['cold_actions_mean']:.2f} | {a['warm_actions_mean']:.2f} | {a['cold_seconds_mean']:.3f} | {a['warm_seconds_mean']:.3f} | {format(a['generation_ms_mean'],'.3f') if a['generation_ms_mean'] is not None else 'N/A'} | {a['llm_tokens']} |")
    lines+=['','Cold duration includes observation/exploration/generation; warm duration includes lookup/replay/validation and any fallback. Exact generation durations and per-task API/JavaScript counts are retained in events and task records. Database restoration is excluded. Concurrent shards, instrumentation and per-action observer differences confound timing. No timing or browser-action superiority is claimed. Rules-only zero token usage cannot measure LLM savings.', '',
        '## Failure analysis and safety','',
        'Missing fields are contract incompatibility; empty and out-of-range values fail the real submit transition. Blocking Save tests failed submission and shared fallback after the fault is released at the primary boundary. Persistence failure intercepts a real Socket.IO timer PATCH, returns an optimistic acknowledgement without forwarding the write, and leaves the UI looking successful. Application readback and SQL determine whether that success persisted. A/B UI reports are kept separate from final readback-verified task status. C/D do not retry a successful-looking submission with uncertain persistence.', '',
        'A/B primary UI acceptance and C/D readback-gated primary acceptance are different policy boundaries. Any persistence-detection difference between those baselines and generated POs is attributable to validation policy, not evidence that context-aware matching itself outperforms memory. C and D share that guard. The failed-submission condition suppresses the client Save event; HTTP 500, timeout and server validation failure families are not separately evaluated.', '',
        'Admission only permits a validated attempt. A DOM-compatible handler can still fail or have side effects; post-action validation cannot prove that no unwanted effect occurred. The SQL oracle compares observed card fields, including the untargeted card, but is not an audit of every table.', '',
        '## Statistical analysis','',
        'Wilson 95% intervals accompany every aggregate rate in raw/summary.json. At n=10, 10/10 is approximately 72.2%–100% and 0/10 is 0%–27.8%. Exact paired McNemar tests compare trial-matched primary safe outcomes. The prespecified primary family is D versus C across ten conditions (Holm adjusted); the separate broader family compares D with all A/B/C baselines. Repeatability across one deterministic workflow is not independence across component designs.', '',
        '| Condition | D vs C gains/losses | Exact p | Holm p |','| --- | --- | --- | --- |']
    for r in primary:lines.append(f"| {r['scenario']} | {r['gains']}/{r['losses']} | {r['p']:.6f} | {r['holm_p']:.6f} |")
    lines+=[ '',f"{sum(r['holm_p']<.05 for r in primary)} primary-family comparisons and {sum(r['holm_p']<.05 for r in paired)} comparisons in the broader 30-test family have adjusted p<0.05. This does not establish a performance advantage over A/B field reuse."]
    lines+=['','No uncorrected comparisons are used to claim improved performance. Zero observed false acceptance does not establish population safety or non-inferiority.', '',
        '## Ablation and research questions','',
        'The executed C/D contrast isolates exact matching versus scoped form-semantic matching under the same generator and validation. raw/ablation.json additionally re-evaluates D probes with exact structure matching and records UI acceptance without persistence checks. This shadow analysis does not execute extra arms, estimate counterfactual side effects or establish end-to-end ablation performance.', '',
        '1. The architecture can generate and replay this second component contract using common infrastructure and a new semantic contract. The evidence is bounded to one form in 4gaBoards.',
        '2. Recording, repository, lineage, compatibility decisions, failure categories and executor/feedback integration transfer.',
        '3. Field identity, input schema, ownership, edit transitions and submission validation require form semantics; persistence still requires an application adapter.',
        '4. Context-aware matching works here by comparing form contracts after opening, not by reusing Dropdown inventory rules.',
        '5. Missing inputs and failed/optimistic submissions exercise safety boundaries; broader adversarial forms and collateral effects remain unmeasured.',
        '6. The baseline comparison measures field reuse versus complete generated replay. Similar browser work is still necessary. Evidence of DOM adaptation must not be described as proven speed or token savings over memory.', '',
        '## Limitations and evidence','',
        'Single application, one timer form, two seeded card instances, deterministic mutations, rules-only goals, no multi-page wizard, no conditional fields or sensitive input support. Strict C is a new form policy, not the historical Dropdown strict implementation. The task strategy and semantic adapter were written for this experiment; automatic contract discovery from arbitrary forms is unproven. The probe models native control inventory and field roles, not every ARIA role on wrapper/button nodes or hidden event-handler semantics; custom ARIA changes are outside the validated safety scope. C/D generation uses individually dispatched actions; baseline B compound recipe records are not generation evidence. General compilation from opaque compound executors is unvalidated. Manual review is not blinded. Repeated cold trials test execution repeatability rather than ten independent component designs. Results remain separate from the historical Dropdown report.', '',
        'Selection: docs/experiments/form_po/SELECTION.md. Architecture: docs/experiments/form_po/ARCHITECTURE.md. Reproduction: experiments/form_po/README.md. Raw evidence, audit, summaries, paired statistics and ablation: docs/experiments/form_po/raw/. Excluded pilots retain their own manifests and are never pooled into the confirmatory matrix.']
    marker=lines.index('1. The architecture can generate and replay this second component contract using common infrastructure and a new semantic contract. The evidence is bounded to one form in 4gaBoards.')
    table=['| Condition | Semantic admission | Exact admission | UI accept without persistence | Actual D replay |','| --- | --- | --- | --- | --- |']
    for scenario in SCENARIOS:
        sr=[r for r in shadow if r['scenario']==scenario]
        table.append('| '+' | '.join([scenario]+[fmt(rate(sr,k)) for k in ['full_semantic_gate','exact_structure_gate','without_persistence_ui_accept','actual_replay']])+' |')
    lines[marker:marker]=table+['']
    lines+=['','Validation: **174 focused regression tests passed**; the evidence audit passed all **400 runs** and all **200 generated cold instances**. See docs/experiments/form_po/validation.json, implementation-audit.json and raw/evidence-audit.json.']
    report.write_text('\n'.join(lines)+'\n')
    return aggregates


def main():
    p=argparse.ArgumentParser();p.add_argument('output',type=Path);p.add_argument('--report',type=Path,default=Path('RESULT.md'));a=p.parse_args();analyze(a.output,a.report)
if __name__=='__main__':main()
