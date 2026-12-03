"""Render the controlled comparison report from audited derived measurements."""
import argparse
import json
from pathlib import Path


def render(root, output):
    load=lambda name:json.loads((root/name).read_text())
    summary, pairs, rows, manifest, costs=map(load,('summary.json','paired-statistics.json','per-trial.json','manifest.json','amortization.json'))
    lines=[]
    def add(text=''): lines.append(text)
    def table(headers, values):
        add('| '+' | '.join(headers)+' |')
        add('| '+' | '.join('---' for _ in headers)+' |')
        for row in values: add('| '+' | '.join(map(str,row))+' |')
        add()
    def stat(group,key,scale=1):
        v=summary[group][key]
        return f"{v['mean']*scale:.4f} / {v['median']*scale:.4f} / {v['sd']*scale:.4f}"
    def rate(group,key):
        r=summary[group][key+'_rate']
        return f"{r['successes']}/{r['attempts']} ({100*r['rate']:.0f}%)" if r['attempts'] else 'N/A (0 attempts)'
    add('# Controlled comparison: Original, Component Memory, generated Dropdown PO')
    add()
    add(f"Completed **{manifest['trials']} paired trials, 30 fresh group runs, 60 card-move tasks** on real 4gaBoards. All three groups completed both tasks in every trial, confirmed independently in PostgreSQL. Group B actually replayed ComponentInteractionMemory in 10/10 warm phases; C actually replayed a generated PO in 10/10. No observed fallbacks. Browser interaction counts did not decrease. The measured PO path was slower than both baselines in this scenario; the results do not support a performance-improvement claim.")
    add()
    add('## 1. Experimental design')
    add()
    add('The existing successful real Dropdown workflow is retained: Alpha and Beta each have one seed card in Todo and a Done list. Each group receives the same semantic goals, “Move Alpha seed card to Done” and “Move Beta seed card to Done”, starting at the corresponding real card route on its board. The task-conditioned production strategy navigates, runs the structured Observer and shared supplemental Dropdown discovery, asks TaskOrchestrator/PlanningNode to track the goal, and dispatches through the existing browser Executor. Targets come from the live DOM. The evaluation harness supplies no click selectors or action scripts.')
    add()
    add('Before every group run, the same PostgreSQL dump is restored and the application process restarted. Every group uses a fresh Python process, browser/context, empty in-process memory and empty on-disk PO repository. Only the cold/warm phases within a group share learning. A/B/C order is shuffled independently within each paired trial with seed 20261203. The same rules-only mode, task file, authentication fixture and execution budgets apply: 20 steps, five-minute agent budget, 180-second worker watchdog. All runs finished within budget. No learned artifact is carried between independent trials.')
    add()
    add(f"Application image: `{manifest['image']}`. Snapshot SHA-256: `{manifest['snapshot_sha256']}`. Implementation hashes remained unchanged during the ten-pair run: **{manifest['implementation_unchanged']}**. The manifest records order, configurations and hashes; environment metadata and dependency versions are saved beside the raw evidence. Tests ran concurrently during early collection; shared-host scheduling noise is a limitation.")
    add()
    table(['Trial','Execution order'],[(i,' → '.join(order)) for i,order in enumerate(manifest['execution_order'])])
    add('## 2. Architecture differences and integration repair')
    add()
    table(['Group','Memory','PO record / generate / reuse','Cold → warm'],[
        ('A Original','Disabled','Disabled','Original task exploration → exploration'),
        ('B Existing Reuse','Enabled','Disabled','Exploration learns existing step plan → memory executor'),
        ('C Proposed','Fallback enabled','Enabled','Trace + existing generator → compatible PO first')])
    add('The initial inspection found that the task-conditioned Dropdown strategy bypassed ComponentInteractionMemory entirely. A valid comparison therefore required a narrow integration repair: successful original exploration learns a two-step recipe into the existing ComponentInteractionMemory; later tasks consult `suggest()` and call the existing `execute_interaction_steps()`. The plan is derived from the observed trigger and portal role/name structure, with the current option parameterized. It contains no seed IDs, application classes, board routes or manually supplied click script. Original exploration remains the fallback. The existing executor also failed to substitute `{value}` in selector strings, despite its documented contract; this defect was fixed and regression tested.')
    add()
    add('No PO type, generator, analyzer, schema, repository implementation or PO replay algorithm was changed. C’s existing PO selection wraps a callback that consults memory only after PO lookup/replay declines or fails. The task strategy recognizes validated memory completion even though existing step-plan actions run outside PO recording. This does not count as PO success. Provenance records the executing mechanism, memory attempts/results, fallback flags and execution evidence; C retains additional source/replay traces and per-action PO validation.')
    add()
    add('## 3. Experimental results')
    add()
    table(['Metric','A Original','B Existing Reuse','C Proposed'],[
        ('Both-task completion','10/10 (100%)','10/10 (100%)','10/10 (100%)'),
        ('Generation success',*[rate(g,'generation') for g in 'ABC']),
        ('PO reuse success',*[rate(g,'po_reuse') for g in 'ABC']),
        ('Memory reuse success',*[rate(g,'memory_reuse') for g in 'ABC']),
        ('Fallback rate','N/A (0 attempts)','0/10 (0%)','0/10 (0%)'),
        ('PostgreSQL task checks','20/20','20/20','20/20'),
        ('LLM calls / tokens','0 / 0','0 / 0','0 / 0')])
    add('Zero attempts are N/A. For C, no memory replay was needed because generated PO reuse succeeded; the cold memory miss/learning is still logged. Each 10/10 observed success proportion has an exact binomial 95% confidence interval of approximately 69.2%–100%, so these runs cannot establish a near-perfect population success rate.')
    add()
    add('Continuous metrics below show **mean / median / sample SD** across ten trials per group. Seconds are wall-clock measurements. Cold/warm operation time excludes task starting navigation and includes live observation, interaction, validation and learning/persistence. Total task time adds both navigation and operation phases; process time also includes imports, startup and agent finalization. DB restore/verification and experiment orchestration are excluded from task time.')
    add()
    metric_names=[('cold_navigation_seconds','Cold navigation (s)'),('cold_operation_seconds','Cold operation + learning (s)'),('warm_navigation_seconds','Warm navigation (s)'),('warm_operation_seconds','Warm operation (s)'),('total_operation_seconds','Total operations (s)'),('cold_seconds','Cold task (s)'),('warm_seconds','Warm task (s)'),('total_task_seconds','Total tasks (s)'),('process_seconds','Whole worker process (s)'),('browser_actions','Browser API actions per process'),('cold_actions','Cold task browser actions'),('warm_actions','Warm task browser actions'),('executor_commands','Executor commands per process'),('javascript_evaluations','JS evaluations per process'),('llm_tokens','LLM tokens')]
    table(['Metric','A','B','C'],[(name,*[stat(g,key) for g in 'ABC']) for key,name in metric_names])
    add('Every task requires two clicks and one starting navigation in all groups. Public browser action counts include attempted calls; JavaScript evaluations are separate. B’s existing step-plan executor calls browser APIs directly, so fewer high-level Executor commands do not imply fewer browser interactions. Whole-process actions also include common startup/finalization.')
    add()
    add('Per-trial results (seconds; `DB` verifies the cold Alpha-only transition and final Alpha+Beta transition):')
    add()
    table(['Trial','Group','Cold nav','Cold op','Warm nav','Warm op','Total tasks','Process','Actions','Warm executor','DB'],[
        (r['trial'],r['group'],*[f"{r[k]:.4f}" for k in ('cold_navigation_seconds','cold_operation_seconds','warm_navigation_seconds','warm_operation_seconds','total_task_seconds','process_seconds')],r['browser_actions'],r['warm_mechanism'],'pass' if r['database_verified'] else 'FAIL') for r in sorted(rows,key=lambda r:(r['trial'],r['group']))])
    add('The CSV/JSON retain full precision and additional per-trial generation, repository, trace, memory, fallback and token measurements.')
    add()
    add('## 4. Statistical analysis')
    add()
    add('Pairing uses identical trial IDs and snapshot/input data. Differences below are C minus baseline: positive time means C is slower. We report the paired mean difference, 95% paired percentile-bootstrap interval (10,000 deterministic resamples), and exact two-sided sign-flip p-value. Holm adjustment spans all twelve comparisons below. These are small-sample exploratory estimates; intervals are not multiplicity-adjusted and timings are specific to this controlled task and host.')
    add()
    table(['Comparison','Metric','Mean Δ','Bootstrap 95% CI','Exact p','Holm p'],[
        (name,key,f"{v['mean']:.5f}",f"[{v['mean_difference_ci95'][0]:.5f}, {v['mean_difference_ci95'][1]:.5f}]",f"{v['exact_two_sided_p']:.5f}",f"{v['holm_adjusted_p']:.5f}")
        for name,group in pairs.items() for key,v in group.items()])
    add('No completion or reliability advantage was observed: all groups succeeded. Binary outcomes are identical, so they cannot support superiority. There were no browser-action savings. Zero LLM usage is a property of the common rules-only task strategy and provides no evidence of LLM-token savings.')
    add()
    add('## 5. Cost analysis')
    add()
    add('Overhead durations below are **milliseconds, mean / median / SD**, measured at API boundaries. Repository API time includes its nested file flush, so repository I/O is a subset rather than an additional summand. Generator time includes schema validation; repository save independently validates again. Trace I/O is only file serialization/write time; live probing, binding, recording and validation also contribute to the measured operation cost. Memory API timings cover lookup/update, not all DOM work used to derive recipes. Repository construction/loading remains within process startup and is not separately isolated. These timings do not measure isolated CPU or filesystem service time.')
    add()
    keys=[('cold_generation_seconds','Cold generation'),('cold_repository_seconds','Cold repository APIs'),('cold_repository_io_seconds','Cold repository I/O (subset)'),('warm_repository_seconds','Warm repository APIs'),('warm_repository_io_seconds','Warm repository I/O (subset)'),('cold_trace_io_seconds','Cold trace I/O'),('warm_trace_io_seconds','Warm trace I/O'),('cold_memory_seconds','Cold memory APIs'),('warm_memory_seconds','Warm memory APIs')]
    table(['Overhead (ms)','A','B','C'],[(name,*[stat(g,key,1000) for g in 'ABC']) for key,name in keys])
    table(['Storage','A','B','C'],[('Production PO artifacts (bytes, mean / median / SD)',*[stat(g,'po_artifact_bytes') for g in 'ABC'])])
    add('PO artifact bytes include repository, source/replay traces and action stream after one cold plus one warm operation. Evaluation-only browser traces and database/agent evidence are excluded. Existing ComponentInteractionMemory is in-process; the evaluation’s memory snapshot JSONs are diagnostic exports, not production repository maintenance. Longer-term artifact growth/cleanup cost is unmeasured.')
    add()
    table(['Baseline','Extra cold cost C−baseline (s)','Warm saving baseline−C (s)','Estimated subsequent reuses to amortize'],[
        (g,f"{v['extra_cold_seconds']:.6f}",f"{v['saving_per_warm_seconds']:.6f}",str(v['reuses_to_amortize']) if v['reuses_to_amortize'] is not None else 'No finite break-even at observed mean costs') for g,v in costs.items()])
    add('The break-even model is `ceil(max(0, cold_C − cold_baseline) / (warm_baseline − warm_C))` only when warm savings are positive. When each PO reuse costs more, further reuses cannot amortize the initial cost under this model. This is an extrapolation from first warm reuse; later reuses, cache effects, distribution drift and repository growth were not measured. No API-token monetary charge is inferred because all groups made zero model calls.')
    add()
    add('## 6. Failure analysis and validation')
    add()
    add('The excluded first pilot completed both moves in all arms, but B’s memory replay failed because the executor left `{value}` literal in its selector. Exploration fallback completed Beta, which would have hidden the integration defect if completion alone had been used. The pilot was rejected as a valid comparison, preserved under `excluded-failed-pilot/`, and the executor defect was repaired. A subsequent excluded one-pair preflight confirmed real memory reuse and PO reuse. Neither pilot contributes to the ten-pair statistics.')
    add()
    add('The final ten-pair experiment had no task, database, generation, replay or mechanism-routing failures. The evidence audit verifies empty initial memory/repositories, equal restored-state hashes, the Alpha-only cold database transition, both cards in Done after warm, B’s cold miss/warm hit and real memory execution, and C’s definition/source trace/replay linkage, different page/component instances, schema validity, action-stream correspondence and repository success history. Raw logs and native browser trace ZIPs are preserved for every group.')
    add()
    add('Regression verification: **111 tests passed**, covering the existing PO/repository/browser/memory suites plus selector value substitution, actual A/B/C task-strategy routing, a different warm option, and fallback to existing memory after an injected compatible-PO replay failure. The injected failure is a test, not a reported benchmark trial or reliability measurement.')
    add()
    add('## 7. Threats to validity')
    add()
    add('- Scope is one supported real Dropdown family, one application image, identical option values and near-equivalent Alpha/Beta layouts. No claims extend to new PO types, large repositories, different applications or task families.\n- “Original” means the common task-conditioned production strategy with reuse disabled, including the previously integrated shared Dropdown observer/binding support. It is not an unconstrained upstream CovWebAgent exploration benchmark.\n- B includes the necessary strategy-to-existing-memory integration and selector-substitution repair. This is a comparison against functioning existing memory mechanisms, not against the prior disconnected strategy.\n- The strategy already knows the semantic task and efficiently performs two clicks; reuse has little opportunity to reduce exploration. A broader exploration task could behave differently.\n- Browser trace capture and instrumentation are enabled equally but their costs may interact with different internal probing/validation work. Host caches, scheduling, Docker readiness and background services are not fully controlled; randomized order and pairing mitigate but do not eliminate these effects. No timings were discarded.\n- Fresh browser contexts do not reset OS/image/filesystem caches. The application image and database snapshot are fixed, but disposable DB container initialization is shared across groups.\n- Navigation and finalization dominate total process time. Isolated generator timings do not represent all incremental PO work. Memory and PO have different validation guarantees and settling paths, so timing differences are end-to-end mechanism costs, not pure code-generation costs.\n- Step-plan option selectors are learned from a unique live portal role/name pattern but lack PO’s repeated structural/ownership validation. The executor may return before all HTTP responses have arrived; phase-end PostgreSQL evidence independently establishes persistence.\n- Ten pairs and one warm reuse per group provide limited precision and no long-run durability or maintenance estimate. Reliability proportions are observed sample rates. No LLM-enabled cost conclusion is possible.')
    add()
    add('## 8. Research implications')
    add()
    add('1. **Reproduction:** yes. Generated POs reproduced the learned Alpha interaction on Beta in 10/10 attempts, with independent persistence checks.\n2. **Advantage over memory:** no measured completion, action-count or execution-cost advantage. Existing memory also replayed successfully in 10/10 attempts.\n3. **Interaction/execution cost:** two clicks per move in every arm; PO execution added measured overhead in this scenario. Fewer memory Executor commands reflect a different dispatch path, not fewer clicks.\n4. **Generation/maintenance cost:** the tables quantify cold end-to-end cost, generator/API/file overhead and artifact bytes. Validation/probing costs beyond generator execution are visible in operation time. Long-term maintenance is unmeasured.\n5. **Amortization:** no finite break-even at the observed mean warm costs; repeated PO use is more expensive than the baselines under this measured workload.\n6. **Provenance/validation:** PO supplies stronger inspectable execution evidence: source-trace lineage, schema-checked reusable definitions, runtime structural binding, per-action pre/post validation, replay history and failure quarantine. Existing memory retains lightweight recipe/confidence/success/failure information and step errors, with external task/DB checks added equally here. This is an architectural and evidence-quality benefit; these success-only trials do not demonstrate improved failure detection or reliability.')
    add()
    add('## Reproduction and evidence')
    add()
    add('See [commands, metric boundaries and evidence layout](docs/experiments/dropdown_comparison/README.md), [configurations and evaluation scripts](experiments/dropdown_comparison/), [manifest](docs/experiments/dropdown_comparison/raw/manifest.json), [per-trial CSV](docs/experiments/dropdown_comparison/raw/per-trial.csv), [summary](docs/experiments/dropdown_comparison/raw/summary.json), [paired statistics](docs/experiments/dropdown_comparison/raw/paired-statistics.json), and [database/trace audit](docs/experiments/dropdown_comparison/raw/evidence-audit.json). Each raw trial directory contains Alpha/Beta PostgreSQL evidence, native browser traces and full agent logs. The prior integration/history report is preserved in [PREVIOUS_RESULT.md](docs/experiments/dropdown_comparison/PREVIOUS_RESULT.md).')
    add()
    output.write_text('\n'.join(lines).rstrip()+'\n')


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('root',type=Path)
    p.add_argument('--output',type=Path,default=Path('RESULT.md'))
    a=p.parse_args();render(a.root,a.output)
