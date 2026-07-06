# Experimental Design — AIGuide Standalone

## Overview
This document defines experiments to evaluate AIGuide Standalone against the research questions (RQs). It specifies baselines, metrics, AUT selection, experimental procedure, statistical tests, logging, and success criteria. Save outputs to `results/` as JSON logs and webgraph/plantree artifacts for later analysis.

## Objectives (mapped to RQs)
- RQ1 (Coverage & Success): compare coverage and task success between AIGuide and baselines.
- RQ2 (Recovery): measure recovery rate when rules fail and LLM is used for diagnosis.
- RQ3 (Reproducibility): quantify run-to-run variance and the effect of LLM on reproducibility.
- RQ4 (Efficiency & Cost): measure steps, time, and LLM-call cost.
- RQ5 (Memory Value): quantify benefit of Sitemap & Plantree (reduction in revisits, faster completion).
- RQ6 (Ablation): measure impact of disabling components.

## Baselines
1. Rule-based only (disable LLM diagnostic). Config: `ENABLE_LLM_DIAGNOSTIC=0`.
2. LLM-only (aggressive LLM guidance, minimal rules). Config: Best-effort - increase LLM usage and lower rule thresholds.
3. Random explorer (naive baseline): random action selection under same step-budget.

## AUT selection
Choose a representative set of AUTs with varying complexity (suggest at least 4–6):
- Simple form site (login/register)
- Medium site with nested navigation (dashboard + settings)
- Large form site (many fields/selects)
- Real-world canonical AUTs used in repo `results/` (e.g., `unknown`, `faveo`, `petclinic`) — select stable containers/images available in `aiguide_standalone` environment.

Document AUT identifiers and container commands in `experiments/config.yml` (manual step).

## Metrics (definitions)
- Line coverage (%) and branch coverage (%) collected from AUT instrumentation (Istanbul/JaCoCo). Compute delta from baseline.
- Task success rate: percentage of runs that reached target state (as defined per AUT; e.g., reached /dashboard after login).
- Recovery rate: fraction of failed attempts that later succeed within the same run after LLM diagnostic invocation.
- Mean time-to-recovery: average number of steps (or seconds) between first failure and subsequent success.
- Steps per successful run: mean number of agent steps to success.
- Wall-clock runtime per run.
- LLM cost: number of LLM calls and token usage (if available).
- Revisit count: average number of repeated visits to same `StateNode` per run.

## Experimental groups and sample size
- For each AUT and each condition (AIGuide, Rule-only, LLM-only, Random), run N independent trials with different random seeds and/or environment resets.
- Recommended N = 30 per condition per AUT for an initial study (provides reasonable power for many metrics). If runs are expensive, N >= 20 is minimum.
- For ablation studies (disable Sitemap, disable Plantree, disable LLM), use N = 20 per condition.

## Run procedure (per trial)
1. Reset AUT and agent environment (start container / clear results folder).
2. Start agent with config for the experimental condition (environment variables / flags). Record seed.
3. Run agent for fixed step budget or until goal achieved (e.g., max_steps=200). Save `results/<timestamp>_<aut>_<cond>/` with:
   - `coverage.json`
   - `agent_status.json`
   - `webgraph/site_map.json`
   - `plantree/plan_tree.json`
   - `logs/run.log` and `screenshots/`
4. Collect metrics from outputs.
5. Repeat N times per condition.

### Example run command (adapt to your launcher)
```bash
# example: run with rule-based only
export ENABLE_LLM_DIAGNOSTIC=0
export AUT_ROOT_URL=http://localhost:3000
python main.py --aut $AUT_NAME --max_steps 200
```

Note: adapt run wrapper or launcher used in this repo; ensure `results/` path is unique per run (timestamped).

## Data collection and logging
- Standardize a run manifest `results/<run>/manifest.json` including: `aut`, `condition`, `seed`, `start_time`, `end_time`, `max_steps`, `env_vars`.
- Collect coverage JSON, `site_map.json`, `plantree/plan_tree.json`, screenshots and `run.log`.
- Parse and compute metrics into a single CSV per AUT/condition for aggregation.

## Analysis plan
- For continuous metrics (coverage %, steps, time): report mean ± std; compare groups with paired tests where possible (paired t-test or Wilcoxon signed-rank if non-normal). Use unpaired t-test or Mann–Whitney U for independent samples when pairing not possible.
- For proportions (success rate, recovery rate): compute 95% Wilson CIs; compare with chi-square or McNemar's test for paired binary outcomes.
- For revisit counts and other counts: use Poisson or negative-binomial regression if appropriate.
- Correct for multiple comparisons using Benjamini–Hochberg FDR when testing many AUTs/conditions.

## Ablation studies
Run the following ablations (N=20):
- disable LLM (`ENABLE_LLM_DIAGNOSTIC=0`)
- disable Plantree (persisting plan tree off)
- disable Sitemap (disable graph memory)
- disable coverage-driven deep-interaction (if feature exists)
Collect same metrics and report deltas vs full system.

## Reproducibility and seeds
- Use deterministic random seeds where possible and document seeds in `manifest.json`.
- Ensure environment resets between runs (clear cookies, local storage, restart containers).

## Success criteria
- Primary: AIGuide shows statistically significant improvement in coverage and/or success rate vs rule-only baseline on at least 2/3 AUTs in the suite.
- Secondary: AIGuide recovers from failures with higher recovery rate than rule-only, within reasonable LLM invocations (e.g., average ≤ 3 LLM calls per recovery).
- Reproducibility: variance of success rate across repeats should not be significantly larger than rule-only baseline (testable metric).

## Timeline and deliverables
- Pilot (week 1): choose AUTs, verify instrumentation, run N=5 pilot runs per condition.
- Full experiments (weeks 2–4): run N=30 per condition; collect data; run ablations.
- Analysis & report (week 5): compute metrics, run statistical tests, produce figures and tables.

## Outputs to commit
- `aiguide_standalone/RESEARCH_EXPERIMENTS.md` (this file)
- `experiments/config.yml` (AUT list and commands)
- `scripts/run_experiment.sh` (wrapper to start agent and collect results)
- `analysis/` scripts to parse results and produce figures

## Notes & caveats
- LLM cost measurement depends on availability of token/logging from chosen LLM provider. If not available, at least log call counts.
- AUT containers must be stable and instrumented for coverage collection.
- Some AUTs may require authentication or fixtures; document these per-AUT in `experiments/config.yml`.

