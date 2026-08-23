# aiguide_standalone

An LLM-driven agent that explores a running web application on its own and
measures how much of the application's code it managed to execute. You give it a
URL; it logs in, finds the forms, fills them, submits them, follows what it
discovers, and reports line and branch coverage collected from inside the
application under test (AUT).

It is used here to compare coverage-guided exploration against tools like TEMAC
across six instrumented applications, but nothing about it is specific to those
six — the agent is given no site map, no route list, and no hand-written script.

---

## Quick start

```bash
cd aiguide_standalone
./setup_env.sh --venv          # Python deps + Chromium into ./.venv, then verify
nano ../key.sh                 # paste your OpenAI API key, then: source ../key.sh
./run_aiguide_python.sh        # first run: TimeOff on port 3001
```

`setup_env.sh` is idempotent — re-run it whenever something looks off. It never
overwrites an existing `key.sh`.

**[INSTALL.md](INSTALL.md) covers the rest**: what each requirement is for,
manual setup without the script, choosing an interpreter, Docker/AUT details,
and troubleshooting.

### What you need first

| | | |
|---|---|---|
| Python | >= 3.10 | your system, conda, or pyenv |
| Docker | Engine + Compose v2 | your distro |
| An OpenAI API key | in `../key.sh` | you |

Everything else — Playwright, Chromium and its system libraries, the Python
packages — is installed by `setup_env.sh`.

### Check the install

```bash
./check_env.py          # prints what is present, what is missing, and how to fix it
```

---

## Running an agent

The launcher starts the AUT's containers, runs the agent against it, and writes
the results. One AUT for 30 minutes:

```bash
source ../key.sh
python agent_launcher.py --launch-mode sequential --profile online-attention \
       --rule-min 30 --max-steps 8000 --group-id myrun gadael
```

Several at once (they are independent; memory is the limit, not CPU):

```bash
python agent_launcher.py --launch-mode parallel --profile online-attention \
       --rule-min 60 --group-id myrun parabank agilefant realworld 4gaboards
```

Omit the AUT names to run all of them.

### Options you will actually use

| Option | What it does |
|---|---|
| `--rule-min N` | how long to explore, in minutes. This is the main knob |
| `--launch-mode` | `sequential`, `parallel`, or `ablation-sequential` |
| `--profile NAME` | strategy preset — see below |
| `--group-id NAME` | names the output directory. **Use a fresh one per experiment**, or the next run overwrites the last |
| `--max-steps N` | hard cap on agent steps; 8000 is effectively "no cap" for a timed run |
| `--headed` | watch the browser instead of running headless |

Presets: `online-attention` (the default for the results below),
`online-attention-broad`, `full-llm`, `aligned-planning`, `logic-template`,
`reflective-workflow`, `resource-chain`, `role-value`, `state-transition`.

Useful environment variables:

```bash
ENABLE_AUT_SPECIFIC_RECIPES=1   # allow hand-written per-application behaviour
                                # (default 0 — see "Fairness" below)
EXPLORE_BUDGET_FLOOR_MINUTES=55 # keep exploring this long before early-stop
                                # logic may fire; set it near --rule-min
MEMORY_GUARD_TREE_RSS_MB=7000   # raise for heavy SPAs; gadael needs ~6GB
```

### The applications

Each runs in Docker with coverage instrumentation already built in. The launcher
starts and stops them for you.

| AUT | Port | Stack |
|---|---:|---|
| `timeoff` | 3001 | Node / Express |
| `gadael` | 3201 | Node / AngularJS |
| `4gaboards` | 3200 | Node / React |
| `realworld` | 3203 | Node / React |
| `parabank` | 3202 | Java |
| `agilefant` | 3204 | Java |

Also present: `nodebb`, `petclinic`, `keystonejs`, `faveo`, `mern`, `phpmyadmin`.

---

## Reading the results

A run writes to `results/<date>/<aut>/<timestamp>_<aut>_<profile>/`:

| | |
|---|---|
| `logs/` | the run log, plus `coverage_history.json` and `workflow_funnel.json` |
| `screenshot/` | one image per step |
| `webgraph/` | the state graph the agent built |
| `rca_insights.md` | what the agent concluded about its own failures |

Machine-readable output lands in `output_runs/<group-id>_run*/`, where
`coverage.json` holds the summary and `coverage_raw_istanbul.json` the per-file
detail.

### Coverage scopes — read this before comparing numbers

The headline percentage counts every instrumented file, and that is often not
the number you want:

```bash
python scripts/coverage_scope_table.py
```

prints each AUT under three scopes — **full** (everything), **server-source**
(browser-delivered code removed), and **reachable** (also removes code with no
entry point from the UI at all, such as parabank's bundled SOAP demo, which the
agent never saw a link to in 855 explored states).

The scope matters more than it sounds. gadael's frontend bundle is 24,056 of its
33,361 statements; 4gaboards is the opposite, with most of its logic in the
browser, so applying server-source there measures a quarter of the application.

### Plotting

```bash
python scripts/plot_six_aut_trend.py    # coverage curves, tail slope, saturation
```

---

## Where it currently stands

Six applications, n=3, 60-minute runs, `ENABLE_AUT_SPECIFIC_RECIPES=0`:

| AUT | full | server-source | reachable |
|---|---:|---:|---:|
| realworld | 85.62 | 88.74 | 88.74 |
| timeoff | 65.33 | 65.33 | 65.33 |
| gadael | 46.98 | 49.89 | 49.89 |
| 4gaboards | 42.87 | 31.82 | 37.90 |
| agilefant | 39.60 | 39.60 | 39.60 |
| parabank | 39.17 | 39.17 | 48.05 |

Work since that campaign has moved gadael's server-source to 54.20 in a single
60-minute run by reaching navigation that is only disclosed on click; that is
n=1 and not yet citable. See [docs/gadael/gadeal_improve_idea.md](docs/gadael/gadeal_improve_idea.md)
for the full account, including the hypotheses that were tested and rejected.

### Fairness

`ENABLE_AUT_SPECIFIC_RECIPES` defaults to **0**, so no hand-written,
application-named behaviour runs. Coverage produced by such a recipe measures
the person who wrote it, not the agent, and a reader cannot tell the two apart
from a headline number. Set it to 1 only to measure the gap between the generic
path and the hand-written one, and label any such number as an upper bound.

---

## Tests

Run them from the **repository root**, not from this directory — the tests
import `aiguide_standalone.*`, so the parent must be on the path:

```bash
cd ..                                        # repo root
python -m pytest aiguide_standalone/tests/ -q
```

Around 35 failures are expected on a clean checkout: they need Docker services
or a live AUT. Everything else should pass (~1400 tests).

---

## Architecture

Clean Architecture, four layers. The Domain Layer must stay pure Python — no
network, browser, or automation imports.

### Domain entities

- `Resource`: typed resource with `type`, `value`, and lifecycle `status`.
- `PlanningNode`: task node with `goal`, `pre_conditions`, `post_conditions`, `status`, and `child_nodes`.
- `StateNode`: directed-state node with `ui_hash`, `url`, and `captured_resources`.
- `NavigationEdge`: directed transition edge with `action_type` and `target_locator`.
- `ResourcePool`: manager for all discovered resources.
- `TaskGraph`: maintains node/resource relationships and provides:
	- `add_dependency(parent_goal_id, child_node)`
	- `resolve_node(goal_id)`

### Clean Architecture rule

- The Domain Layer must remain pure Python logic.
- Do not import network/browser/automation frameworks in this layer.

## Use Case Layer

### Core business rules

- `ResourcePool`: use-case level resource scheduling view.
- `TaskOrchestrator`: accepts a high-level goal, checks `ResourcePool`, and auto-generates child task paths when resources are missing.
- `CausalInferenceEngine`: receives execution failure signals and dynamically repairs `TaskGraph` paths (for example, switching from consumed-resource paths to producer paths).
- `RestartPlanUseCase`: coordinates `PlanningTree`, `ResourcePool`, and `DirectedGraph` on restart:
	- stores failure context into `ExecutionHistory`
	- resets FAILED/ACTIVE nodes to PENDING
	- supports `keep_resources` policy (for example, keep `CREDENTIAL`)
	- clears directed graph temporary states and resets navigation failure weights
	- provides `should_restart()` based on threshold or environment-crash detection
- `ResourceDrivenDispatcher`: selects next executable PENDING node by resource readiness and activates it; can trigger prerequisite producer insertion when resources are missing.
- `CausalRecoveryLogic`: when a node is FAILED, finds missing resources, injects producer template nodes before retry, and resets the failed node back to PENDING via compensation reset.

### Ports (Abstract Interfaces)

- `BrowserPort.execute_action(command: ActionCommand) -> ActionResult`
- `LLMPort.analyze_page(request: PageAnalysisRequest) -> PageAnalysisResult`

## Adapter Layer

### Interface adapters

- `SemanticAnalyzer`: converts LLM natural language/JSON suggestions into Domain `Action` objects and classifies semantic role (`PRODUCER` / `CONSUMER`).
- `DOMParser`: simplifies Playwright-captured raw HTML and converts it into `StateNode` with resource-relevance hints in `captured_resources`.
- `FailureTranslator`: translates browser/tool failures (for example, `Timeout`, `Text not found`) into use-case level causal failure reports (`FailureSignal`).
- `ResourceAwareViewport`: filters noisy DOM by `current_node.required_resources`, keeps only semantically relevant interactive elements.
- `VerificationAuditor`: converts infrastructure evidence (HTTP status, page text markers, error payloads) into `PlanningStatus.SUCCESS/FAILED` with error context.
- Compatibility wrappers kept: `WebPageAdapter` and `LLMResponseAdapter`.

## Infrastructure Layer

### Framework implementation (Playwright only here)

- `PlaywrightDriver`: concrete `BrowserPort` implementation for browser startup, click, input/fill, screenshot, and state observation.
- `DependencyInjector`: reads environment variables (such as `ENABLE_PLAYWRIGHT`, `PLAYWRIGHT_HEADLESS`, `PLAYWRIGHT_TIMEOUT_MS`, `AUT_ROOT_URL`, `BROWSER_DRIVER`) and injects runtime dependencies.
- `main.py`: starts the full loop through orchestrator + browser driver.
- `MockDriver`: drop-in replacement for `PlaywrightDriver`; upper layers remain unchanged.

### Layer entry points

- `agent_launcher.py` — starts AUTs, runs agents, collects results
- `main.py` — the agent loop itself
- `strategies/` — exploration, form handling, login, recovery
- `agent_framework/` — perception, coverage accounting, viewport filtering
- `core/` — browser driver, structured observer, prompts, logging
- `infrastructure/` — the Playwright driver

---

## Troubleshooting

| Symptom | Cause |
|---|---|
| Run ends in seconds, no results directory | AUT container failed to start — look in `parallel_runs/<group-id>/` |
| `ERR_CONNECTION_REFUSED` mid-run | another launcher tore the containers down; pass `--no-stop-existing` when running concurrently |
| Agent stops long before `--rule-min` | raise `EXPLORE_BUDGET_FLOOR_MINUTES` toward your run length |
| Killed around step 20-30 | memory guard; raise `MEMORY_GUARD_TREE_RSS_MB` |
| Container name conflicts that will not clear | sidecars from another compose project: `docker rm -f $(docker ps -aq --filter name=<aut>)` |

More in [INSTALL.md](INSTALL.md#troubleshooting).
