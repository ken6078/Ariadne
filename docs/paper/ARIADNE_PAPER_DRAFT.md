# Ariadne: Resource-Dependency-Guided, Workflow-Aware Exploration for Autonomous Web-GUI Testing

> **Draft v0.1** — structured after Liu et al., *Temac: Multi-Agent Collaboration for Automated Web GUI Testing* (arXiv:2506.00520). Numbers marked `[PENDING]` are placeholders awaiting the paired A/B/C ablation runs; only values traceable to logged runs are stated as measured. Do not cite `[PENDING]` cells externally.

---

## Abstract

Automated GUI testing of modern web applications must reach not only many *pages* but the deeper *workflows* — multi-step, precondition-gated interactions (create → edit → submit → verify) that execute the bulk of server-side logic. Recent LLM-agent approaches such as TEMAC show that switching from broad crawling to coverage-guided, agent-driven task generation raises coverage, but they treat task generation as an expensive second phase and give limited attention to two recurring failure modes: (i) exploration *collapse* into low-yield loops around the same page family or business entity, and (ii) *unmet workflow prerequisites*, where the agent repeatedly attacks a downstream feature whose required resources (a credential, an account id, a created record) were never produced.

We present **Ariadne**, a structure-grounded, workflow-aware exploration framework built around an explicit **resource-dependency model** — the "thread through the maze." Ariadne maintains a producer/consumer resource pool alongside a web-state graph (Sitemap) and a task-planning tree (PlanTree), and uses these to (1) ground actions in a stable *structured observer* rather than raw DOM or screenshots, (2) trigger targeted LLM task planning only at *workflow opportunities* rather than on every navigation link, and (3) apply a family of **generalized stagnation-control policies** — family-level low-yield demotion, entity-chain cooling, modal/shell awareness, blocked-frontier activation, and prerequisite-sensitive continuation — to keep the budget on high-yield workflows. We further contribute a **comparable full-stack (browser + server) coverage pipeline** so that cross-AUT comparisons are not distorted by instrumentation artifacts. We evaluate on the six open-source AUTs used by TEMAC/WebRLED and structure the study around five research questions on effectiveness, module contribution, cross-AUT generalization, coverage comparability, and runtime stability.

---

## 1. Introduction

Automated exploration of web applications for code coverage has progressed from random and BFS crawlers (Crawljax) through model/fragment-guided crawling (FragGen, WebExplor) to reinforcement-learning and, most recently, LLM-agent systems (WebRLED, TEMAC). The central difficulty is unchanged: *breadth is cheap, depth is expensive*. A crawler can enumerate every link on a dashboard in seconds, yet the code that actually implements a feature is only executed when the agent completes a **workflow** — for example, in an attendance app, opening the "book time off" form, filling valid values, submitting, and passing server validation.

LLM agents address depth by *reasoning* about what to do next. TEMAC, the strongest recent baseline, does this with multi-agent collaboration: after a broad automated exploration phase builds a knowledge base of states, transitions, and uncovered functions, four GPT-4o agents plan and drive specialized tasks (with a UI-TARS actor for grounding) to execute uncovered functionality, evaluated over a one-hour budget on six open-source web apps. This raises coverage over prior methods, but it leaves open failure modes we observed repeatedly in our own heterogeneous-AUT runs — two of exploration *policy*, and a third of form *grounding*:

1. **Exploration collapse.** Once an agent finds an interactive region, it tends to *loop* there. In our runs this took AUT-specific surface forms — TimeOff cycled among a user entity's edit/detail/schedule/absences pages; 4gaBoards was fooled by modals and empty shell surfaces that look like progress but advance no workflow; Agilefant burned steps re-editing the same mutable object.

2. **Unmet workflow prerequisites.** Downstream features fail silently when their inputs were never produced. In Parabank, transaction workflows were repeatedly attacked without first completing account creation; the real lever is *cross-form reuse of a produced account id* — a producer/consumer resource dependency the agent must model, not guess.

3. **Incomplete form grounding.** Even when the right feature is reached with its prerequisites satisfied, a *page-agnostic, rule-based* fill — the very choice that keeps Ariadne cheap and lets it generalize to unseen apps — can under-specify a multi-field form: a required control is left empty when a namespaced id (`customer.address.city`) collapses onto a shared selector, or when the perception pass omits it. Submission is then rejected with an "is required" wall that one-field-at-a-time error repair cannot clear, and the feature's server logic — its controller and, crucially, its *validation-pass* branch — stays uncovered. Unlike (1)–(2), this mode is not a property of the exploration *policy* but of the action *grounding*: the agent intends the right action yet cannot form a complete, valid submission. It is the tax of a cheap rule-based interaction layer, and TEMAC only avoids it by paying for per-task LLM grounding on every deep step.

These are not distinct bugs to be patched per app; they are instances of a small set of **generalized failure modes**. Ariadne is designed around that observation. Rather than "connect an LLM to a crawler," Ariadne makes the *thread of resource dependencies* first-class: it tracks which resources exist, which actions **produce** vs. **consume** them, and uses that thread — together with a web-state graph and a plan tree — to decide when to plan deeply, when to continue a partially-completed workflow, and when a region has collapsed into a low-yield loop and should be cooled down.

**Contributions.**

- **C1 — A structure-grounded, workflow-aware exploration framework.** Ariadne converts local DOM interactions into *continuable workflow exploration* by combining a structured observer, workflow-opportunity detection, a resource-dependency model that links producer and consumer actions across pages and forms, and a *form-completeness* grounding step that recovers a valid submission when page-agnostic fill under-specifies a multi-field form (§3.2–§3.4).
- **C2 — A set of generalized stagnation-control policies.** Using state abstractions at the granularity of *family*, *entity-chain*, *role-/auth-blocked frontier*, *modal/shell state*, and *workflow-prerequisite gap*, Ariadne suppresses low-yield loops and transfers across AUT-specific failure modes without per-AUT hardcoding (§3.5).
- **C3 — A comparable full-stack coverage pipeline.** We merge browser and server coverage, normalize per-AUT harnesses, fix a fixed instrumentation denominator, and tag each measurement with a comparability tier so empirical conclusions are not corrupted by instrumentation artifacts (§3.6, §4.2).

---

## 2. Background and Motivation

### 2.1 Coverage-guided web GUI testing

Classical crawlers maximize *state* discovery: Crawljax builds a state-flow graph from DOM mutations; later work adds fragment- or model-guidance and RL-based action selection. These reach many states but under-execute deep server logic because they lack a notion of *task* — a coherent, multi-step user intent. Coverage-guided task generation (TEMAC) reframes the problem: use observed pages, transitions, and *coverage gaps* to generate higher-level tasks, and separate task **planning** from **execution**.

### 2.2 The TEMAC baseline and where we diverge

We treat TEMAC as the primary comparison point and deliberately reuse its evaluation subjects. Table 1 summarizes the alignment and the divergence.

**Table 1. Ariadne vs. TEMAC (conceptual).**

| Aspect | TEMAC | Ariadne |
| --- | --- | --- |
| Primary driver | Broad exploration, then multi-agent deep tasks | BFS/frontier + family priority runs continuously; deep planning is *conditionally* triggered |
| When to go deep | After coverage stagnation, build knowledge base → switch to LLM agents | Live *opportunity score* + workflow gate; probe/supervisor validation |
| Planning inputs | Discovered states, transitions, coverage gaps, domain knowledge | Sitemap/PlanTree/GraphPlan, structured widgets, low-coverage files, **resource pool** |
| Task execution | Specialized LLM agents (4× GPT-4o) + UI-TARS actor | Targeted planner (GPT-4o) + structured-observer widget grounding + live micro-repair |
| Stagnation handling | Implicit in agent collaboration | Explicit generalized stagnation-control policies (§3.5) |
| Prerequisite handling | Domain-knowledge driven | Explicit producer/consumer **resource-dependency chains** |
| Evaluation | Avg. code coverage over 6 AUTs, 1-hour budget | Same 6 AUTs; coverage tagged by comparability tier; strict 30-min runs reported separately |

The key research framing is therefore **not** "can we generate tasks?" but **"can we keep the budget on high-yield workflows and choose the rare moments where deep planning beats cheap BFS?"**

### 2.3 The failure modes, abstracted

The heterogeneous, app-specific symptoms we observed are surface manifestations of a *small, fixed set* of failure modes (Table 2). Two properties of how the framework is built and read are essential, and are precisely what separate a generalization claim from per-AUT tuning:

1. **One control layer, uniformly applied.** Every policy in Table 2 is active on *every* AUT in *every* run — there is no per-AUT switch, threshold table, or code branch that selects a remedy for a given app. An AUT appears in the *witness* column only because that mode happens to dominate there; the mapping is an **analysis lens for reading results, not a build recipe**. Most modes are witnessed by more than one AUT, and several co-occur within a single run.
2. **No AUT-specific identifiers inside the policies.** The policies key on *universal* web conventions — an `Id`-suffixed parameter denotes a resource id in essentially any server-rendered app; a route family is derived structurally; a shell/blank surface is detected behaviorally — never on a hand-built table of domain nouns (`story`, `payee`, `absence`). Per-AUT configuration is confined to environment bring-up and the coverage harness (§3.1, §3.6), which is evaluation infrastructure orthogonal to the exploration method. This is what makes RQ3 a genuine transfer test rather than a re-description of tuning.

We separate two *kinds* of failure. The first four rows are **exploration-policy** failures — low-yield loops or mis-prioritized frontier — remedied by the always-on stagnation controls of §3.5 and the online attention audit of §3.4.1. The last is a **grounding** failure, remedied inside the page-agnostic form handler itself (§3.4); under-grounded submissions and mis-prioritized exploration are genuinely different problems and take different fixes.

**Table 2. General failure modes and their app-agnostic control policies.** *Every policy runs on every AUT; the witness column names where each mode dominates, not a per-AUT configuration.*

| General failure mode | App-agnostic control policy (always on) | Witness AUTs (where it dominates) |
| --- | --- | --- |
| Same-entity low-yield chain (looping the edit/detail/sibling pages of one object) | entity-chain cooling + mutable-object budgeting | TimeOff (user edit/schedule/absences), Agilefant (project/iteration edit) |
| Shell-like surface without workflow progress (modal / spinner / blank "false progress") | modal / shell awareness | 4gaBoards; any SPA-style app |
| Frontier blocked until a role / auth change | pre-switch preservation + blocked-frontier activation | Gadael (cross-role); any multi-role app |
| Unmet workflow prerequisite (consumer attempted before its producer) | producer→consumer resource-dependency reasoning + mutation-aware revisit (§3.4.1) | Parabank (account→transaction), Agilefant (create→detail) |
| Incomplete grounding of a multi-field form ("is required" wall; one-field repair loops) | pre-submit completeness sweep (§3.4) | Parabank / Agilefant; any namespaced-field form |

---

## 3. The Ariadne Framework

### 3.1 Architecture overview

Ariadne is organized as a closed **Perceive → Decide → Act → Evaluate** loop over four layers (Fig. 1):

1. **Initialization Layer** — execution configuration, runtime parameterization, and AUT environment bring-up (compose, coverage harness, health checks, bootstrap credentials).
2. **Perception & Analysis Layer** — page observation, structured interpretation, semantic resource filtering, and DOM/form/link analysis, producing a stable *state representation* (§3.2).
3. **Decision & Execution Layer** — a decision-state controller routing between a rule-based strategy path and an LLM diagnostic/repair path, then action selection and browser execution (§3.4).
4. **Feedback & Evaluation Layer** — outcome diagnosis, graph/plan-memory update, coverage/trace evaluation, logging/snapshot export, and historical replay/recovery feedback (§3.6).

```
Init ─▶ Perception ─▶ Decision ─▶ Feedback ─┐
  ▲                                          │
  └───────── memory / coverage / results ◀───┘
```
*Figure 1. Four-layer closed loop. The Feedback layer's memory and coverage deltas re-enter Perception and Decision, closing the loop.*

A guiding design constraint is **page-agnosticism**: there is no `if goal == LOGIN` branching and no page-type inference. Any page carrying form fields is handled by a *single* generic form handler; specialization comes from *memory and resources*, not from hardcoded per-page logic. On revisiting a UI state, the agent first checks the state graph for a historically successful action payload and reuses it; otherwise it fills from the resource pool plus a synthetic-data generator. Post-submit success is judged uniformly by *state transition* (new UI hash ≠ old) or explicit success signals.

### 3.2 Perception: the structured observer and state representation

Ariadne prefers **structured DOM/role/text/selector signals over screenshots**. The Perception layer:

- observes the live page (URL, title, DOM, interactive elements);
- extracts a *structured observer* summary — widgets, sections, roles, form fingerprints, and input affordances — that is more stable across re-renders than raw DOM;
- detects forms, links, error messages, success signals, and page type;
- performs **semantic resource filtering**: it keeps only interactive elements relevant to the current node's required resources, discarding navigational noise;
- emits a *state node* keyed by a UI hash, together with `captured_resources` hints.

The structured observer is the grounding substrate for everything downstream: workflow-opportunity scoring, widget-level action selection, and live re-grounding after a UI transition all read from it rather than from perception selectors, which we found match the wrong element (e.g. a generic `button[type="button"]` navbar toggle) and pollute the signal.

### 3.3 Memory: web-state graph, plan tree, and the resource pool

Ariadne keeps three complementary memories:

- **Sitemap (WebGraph)** — a directed web-state graph. Nodes are observed UI states (`ui_hash`, `url`, `captured_resources`); edges are transitions carrying `action_type` and a target locator, plus a success/dead-end mark and a navigation failure weight. It answers *"where have I been, what transitions worked, what is a dead end."*
- **PlanTree** — a task-planning tree that decomposes a high-level goal into ordered subtasks with pre-/post-conditions and status, plus *alternative* branches for retry/recovery. It answers *"what am I trying to accomplish and how do I repair it if a step fails."*
- **Resource Pool** — the distinguishing memory. A typed set of `Resource(type, value, status)` objects (e.g. `CREDENTIAL`, `ACCOUNT_ID`). Every observed/executed action is classified as a **producer** or **consumer** of resource types (semantic role classification). This makes workflow prerequisites explicit: a consumer node is *not ready* until its required resources exist, and when they are missing Ariadne can insert the corresponding **producer** node before retrying — the mechanism behind Parabank-style cross-form account-id reuse.

Sitemap answers *world state*; PlanTree answers *task plan*; the Resource Pool answers *what must exist first*. Together they turn "find the next clickable element" into "find the next **resource-ready**, dependency-satisfied step."

### 3.4 Workflow-aware exploration

The default driver is **BFS/frontier exploration with family priority** — cheap, and still our main coverage source. On top of it, deep LLM planning is *conditionally* triggered:

- **Targeted opportunity trigger.** A live opportunity score decides when to open a bounded targeted-task window. Crucially it is gated: a **workflow gate** refuses to trigger when a page carries only navigation/frontier context and no true form/workflow control, and a **nav-task rejection** filter discards one-click "go to Categories/Recent/Users" tasks as BFS work. This directly answers "choose the rare moments where deep planning beats BFS." (Env knobs: `ENABLE_TARGETED_OPPORTUNITY_TRIGGER`, `TARGETED_OPPORTUNITY_MIN_SCORE`, `TARGETED_OPPORTUNITY_WORKFLOW_GATE`, `TARGETED_REJECT_NAV_TASKS`, `TARGETED_OPPORTUNITY_LOCAL_SCOPE`.)
- **Local opportunity scope.** Targeted tasks stay near the current productive page family (with parent/child family matching, so `/admin/manage` and `/admin/manage/privileges` are treated as compatible) rather than jumping globally.
- **Targeted planner + live grounding.** The planner emits an *intent*; the structured observer grounds it to concrete widgets. Each widget exposes `allowed_actions`, and the planner is constrained to choose an action from that set.
- **Live micro-repair.** Because a click that opens a form changes the UI, Ariadne **re-observes after every task action** and re-grounds the next semantic step against the *latest* structured-observer snapshot. If grounding fails (stale/incompatible widget-action pair), a bounded *repair* step is requested from a live micro-planner instead of immediately abandoning the task, and the failure is recorded (`failed_groundings`, `live_replans`).

#### 3.4.1 Online attention audit (LLM-steered frontier reallocation)

The targeted trigger above *executes* workflows; the **online attention audit** is a complementary and, empirically, the highest-impact LLM hook (it is the mechanism behind the best-observed results of §5.1). Crucially, **it does not generate actions** — its system prompt is explicit that its only job is to decide *which candidate URLs and page families deserve more attention next*. Execution stays entirely with the rule-based BFS/frontier driver; the audit only re-weights that driver's priorities. This makes deep LLM reasoning cheap (one bounded call per audit) and safe (it can never emit a malformed action), yet lets it correct the two *policy* failure modes of §1 (the grounding mode of §1 is handled in the form handler, §3.4.2).

- **When it fires.** The audit is periodic and *evidence-gated*, not per-step. It triggers on any of: a time interval (~90–120 s), sufficient **state/URL growth** (≥40 new states or ≥8 new URLs since the last audit), a **coverage stall** (≥20–25 no-gain steps), or **mutation evidence** — a recent create/update/prerequisite signal combined with an active mutation context. A minimum start step and a minimum inter-audit gap bound its frequency.
- **What it may choose from.** The candidate set is closed and drawn from memory, so the model cannot invent targets: overlooked visible links and unvisited site-map edges, plus mutation-derived candidates — *created-object contexts*, *workflow todos* (`state_transition_revisit` / `prerequisite_route_reached`), and *prerequisite-followup windows* harvested from the resource/plan memory of §3.3.
- **What it sees.** Current URL/family, trigger reasons, live coverage (line/branch/stall count), a compact structured-observer snapshot (page type + up to 10 elements), graph context (productive vs. dead-end families, attention notes), and *recent attention stats* — the history of what was already boosted, so it avoids re-boosting the same target.
- **What it returns** (constrained JSON, temperature 0): at most **3 `boost_urls`**, **2 `boost_families`**, and **2 `deprioritize_families`**, each with a reason. These map to bounded, time-limited adjustments to the frontier score: a boosted URL receives a decaying bonus (~1.25–4.0) for ~24 steps, has its cooldown/route-pressure cleared, and is queued as a *family-breakthrough* URL; a boosted family gets a smaller bonus and may set a short local focus; a deprioritized family gets a light penalty (~1.0–2.0) for ~20 steps. A **repeat-boost decay** prevents fixating on the same family/URL unless fresh mutation evidence reappears.
- **Mutation-aware revisit — the key idea.** Ordinarily an already-visited route is low priority. The audit *inverts* this when a create/update/prerequisite signal exists: revisiting a seen route becomes valuable because the underlying state may now have changed. This is precisely what broke the Parabank and Agilefant plateaus (§5.1): once a **producer** action creates an object (an account, a story), attention is steered *back* to the previously prerequisite-blocked **consumer** route — the online realization of the resource-dependency thread (§3.3) and the online counterpart to the offline stagnation controls of §3.5.

The audit is enabled by `ENABLE_ONLINE_ATTENTION_AUDIT`; the *online-attention* run profile combines it with `LLM_PLANNING` and `ENABLE_LLM_VALUE_ESCALATION` (§4.3). Every decision is logged to `logs/online_attention_audit_history.json` for post-hoc attribution.

Two auxiliary tools validate and recover suspicious states, and are ablatable so their cost can be isolated:

- **Verified Probe** — micro-deep probing of candidate links/controls, grounded in structured-observer candidates; tiny gains are treated as *weak* success and cooled down (`VERIFIED_PROBE_MIN_USEFUL_GAIN`) to avoid repeat low-ROI attention.
- **Supervisor** — an independent recovery mechanism for stuck/false-finish states, with a **deterministic rescue before LLM rescue** policy: fixed, reproducible rules attempt to break out first, and the LLM is the fallback (also preserving progress under LLM quota exhaustion).

#### 3.4.2 Form-completeness grounding

The generic form handler fills fields from the resource pool, historical payloads, and a synthetic generator (§3.1). Because that fill is *page-agnostic* and rule-based, it can under-specify a multi-field form — the incomplete-grounding failure of §2.3 — leaving a required control empty when a namespaced id (`customer.address.city`) collapses onto a shared selector or when the perception pass omits it. A **pre-submit completeness sweep** closes this gap without per-AUT knowledge: immediately before submission it scans the *live DOM* for every visible, enabled, still-empty fillable control *within the target `<form>`* (the form of the just-filled field, else the form with the most empty controls; search/filter boxes excluded) and fills a type-appropriate value, dispatching `change`/`blur` so framework-managed models (ExtJS/React/Vue/Angular) register it. Crucially it does **not** gate on the HTML `required` attribute: server-side-validated apps (Struts/Spring/PHP) mark nothing `required` in the DOM yet still reject "is required" from the server, so a required-attribute gate — our first, ineffective design — fills nothing on exactly the forms that need it. Operating on the rendered DOM with the element's own escaped id also sidesteps the selector-collapse that truncated `customer.address.city` in the reconstructed field list, and makes the sweep robust to whichever upstream cause — collapse, perception miss, or a spent re-attempt — left the field empty. The sweep is guarded against auth/account/config records (it never edits the logged-in principal's own fields, an observed way to lock oneself out) and is a bounded, deterministic step — the cheap structural counterpart to issuing a fresh per-field LLM fill on every submission. Empirically it removes the recurring "is required" rejection storms on Parabank register/bill-pay and Agilefant multi-field creates, letting those workflows commit and cover their server-side *validation-pass* branches. (Env knob: `FORM_COMPLETENESS_SWEEP`.)

### 3.5 Generalized stagnation control

This is the component with the most research weight, and the one Table 2 motivates. These policies form a **single, always-on control layer**: all of them run on all AUTs, none is selected per app, and none contains an AUT-specific identifier (§2.3). Instead of patching each AUT, Ariadne detects and controls low-yield loops at reusable *state abstractions*:

- **Family-level low-yield demotion.** When a *page family* is visited repeatedly with no new coverage, the whole family is demoted, not just the single URL.
- **Entity-chain cooling.** When sibling pages of the same *business entity* (edit/detail/schedule/absences of one user) churn without yield, the entire chain is cooled.
- **Modal / shell awareness.** Surfaces that are only shells, popups, spinners, or blank are recognized as *false progress* and do not count as workflow advancement.
- **Blocked-frontier activation + pre-switch preservation.** High-value goals that the current role/auth cannot reach are *preserved*; when a role switch or auth change releases the block, they are activated with priority instead of being lost.
- **Auth evidence scoring.** Login success is judged from multiple positive/negative signals rather than a single cue, avoiding both false-login acceptance and killing a genuinely valid session. (An observed pitfall: an authenticated `#/home` inheriting a pre-auth cooldown and terminating a valid admin hub early — fixed by an auth-context reset that re-opens landing-route scanning on successful auth.)
- **Prerequisite-sensitive continuation.** Backed by the resource pool (§3.3): a consumer workflow that lacks its inputs triggers producer insertion rather than repeated failed attempts.

The claim is that these are *state-level controls over low-yield exploration loops*, and RQ3 tests whether they transfer across the heterogeneous failure modes of Table 2.

### 3.6 Comparable full-stack coverage

Coverage comparability is treated as a first-class experimental prerequisite, not a footnote:

- **Browser + server merge.** Front-end interaction coverage and back-end logic coverage are merged (Istanbul-compatible collector).
- **Fixed-denominator instrumentation.** We pre-instrument all production server source before exploration to fix a zero-count universe, avoiding the drifting-denominator artifact that once produced a false 100% (e.g. a dynamic V8 adapter reporting only executed ranges: 49 statements / 21 branches vs. a correct 8,981 statements / 2,762 branches after source instrumentation).
- **AUT-specific harness normalization** and **version alignment** (e.g. building the exact `gadael@0.1.4` subject rather than an incidental Docker image version).
- **Comparability tier tagging.** Each measurement is tagged: *paper-comparable* (e.g. TimeOff whole-app), *server-source-only* (e.g. Gadael, not yet whole-app comparable), or *internal-only* (e.g. NodeBB, used for mechanism development but excluded from the 6-AUT paper average).

---

## 4. Experimental Setup

### 4.1 Applications under test

We adopt the six open-source AUTs from TEMAC/WebRLED — **Realworld** (blog), **4gaBoards** (collaboration), **TimeOff** (attendance), **Gadael** (leave management), **Parabank** (finance), **Agilefant** (project management) — spanning multi-role, form-heavy, workflow-heavy, and shell-heavy applications. NodeBB is used **only** for internal mechanism development and is excluded from the paper average.

> Onboarding status (transparency): all six AUTs now produce coverage measurements (Table 3), but at differing comparability tiers and with meaningful run-to-run variance. TimeOff and Realworld have stable whole-app harnesses; Gadael is currently *server-source-only* at a version-aligned fixed denominator (9,305 statements / 2,893 branches); 4gaBoards, Parabank, and Agilefant produce coverage but their best runs are not yet reproducible/stable. Final claims are made only at a stated tier, and best-observed numbers are labeled as such rather than as stable means. `[PENDING: lock per-AUT comparability tier and report stable means before whole-app cross-method claims.]`

### 4.2 Metrics and comparability rules

Primary metric: **line and branch code coverage** at a fixed denominator, plus **coverage-over-time** curves. Comparability rules: (1) same AUT, same scope, fixed denominator — server-only and whole-app numbers are never averaged together; (2) TEMAC-protocol claims require reproducing its one-hour budget and repetition count, so our strict 30-minute runs are reported *separately*; (3) each run records feature flags, LLM model/quota state, bootstrap-credential flow, and coverage checkpoints; (4) if targeted planning/probe/supervisor did not actually fire (e.g. blocked by LLM quota), the result is attributed to the structural driver only.

### 4.3 Model configuration

For fair comparison with TEMAC's four GPT-4o planning agents, the default comparison model is **GPT-4o** (`gpt-4o-mini` retained only for low-cost smoke runs). We note explicitly that Ariadne performs action grounding with the structured observer and widget grounding and does **not** reproduce TEMAC's UI-TARS actor; we therefore do not claim a full reproduction of the TEMAC agent stack.

**Run profiles.** Experiments are launched under named profiles that fix the LLM-hook configuration: *structural* (no LLM hooks; = ablation group A), *aligned-planning* (`LLM_PLANNING` + `ENABLE_LLM_VALUE_ESCALATION`), and *online-attention* (`LLM_PLANNING` + `ENABLE_LLM_VALUE_ESCALATION` + `ENABLE_ONLINE_ATTENTION_AUDIT`, §3.4.1). The best-observed results in Table 3 are all from the *online-attention* profile; its only difference from *aligned-planning* is the online attention audit, so an aligned-planning vs. online-attention comparison isolates the audit's contribution.

### 4.4 Ablation design

We evaluate three cumulative configurations (answering RQ2):

| Group | Enabled | Question |
| --- | --- | --- |
| **A — Structural baseline** | BFS/frontier + structured observer + graph memory; targeted/probe/supervisor OFF | How far does structure-grounded exploration alone go? |
| **B — Targeted planning** | A + opportunity trigger + workflow gate + live grounding/micro-repair | Does workflow-aware task planning add net coverage? |
| **C — Validation/recovery + stagnation control** | B + Verified Probe + Supervisor + generalized stagnation policies | Do recovery and stagnation control improve *successful workflows* without slowing exploration? |

Each configuration is repeated multiple times per AUT; A/B/C are prioritized on TimeOff first (stable harness), then extended AUT-by-AUT as harnesses reach a comparable tier.

**Planned single-factor comparison — online attention audit (§3.4.1).** Because the *online-attention* and *aligned-planning* run profiles differ only in `ENABLE_ONLINE_ATTENTION_AUDIT`, running the same AUT under both profiles isolates the attention audit's net contribution as a clean single-factor ablation (the two profiles are otherwise identical: `LLM_PLANNING` + `ENABLE_LLM_VALUE_ESCALATION`). This is the most direct test of the mechanism credited with the Table 3 plateau breaks (Parabank, Agilefant). `[PENDING — not yet run: aligned-planning vs. online-attention on Parabank and Agilefant, ≥3 repeats each, per §4.2 rules.]`

### 4.5 Research questions

- **RQ1 (Effectiveness).** To what extent does Ariadne's workflow-aware exploration improve coverage over prior automated web-exploration methods (Crawljax / FragGen / WebExplor / WebRLED / TEMAC) across heterogeneous AUTs, in both final coverage and coverage-over-time?
- **RQ2 (Module contribution).** Which components (structured observer, workflow opportunity, family-local weighting, role cycling, probe/supervisor, entity-chain cooling, auth evidence scoring) contribute most to coverage and stability?
- **RQ3 (Generalization).** Does a single always-on policy set — with no AUT-specific identifiers — control the same general failure modes (Table 2) across their diverse per-AUT manifestations, i.e. does each policy transfer to ≥2 heterogeneous AUTs rather than helping only its witness app?
- **RQ4 (Comparability).** How does comparable full-stack coverage collection affect the validity of the empirical conclusions (which method looks stronger, which AUT looks harder)?
- **RQ5 (Stability).** Does Ariadne reduce premature termination, ineffective rescue, and false-completion, yielding more stable sustained exploration?

---

## 5. Results

> This section reports only logged measurements; all comparative cells against baselines and the completed A/B/C grid are `[PENDING]` until the paired runs finish under §4.2 rules.

### 5.1 RQ1 — Overall effectiveness

We report **best-observed** coverage per AUT (Table 3). *These are the strongest single runs, not stable averages* — coverage exhibits meaningful run-to-run variance, so per-configuration means with confidence intervals over the A/B/C grid are still `[PENDING]`. The reference column is the per-AUT target set to *exceed* the corresponding prior/TEMAC result; it must be reconciled against the exact reported figures before submission.

**Table 3. Best-observed coverage per AUT (line% / branch%).** Values from run `coverage.json` summaries (`line_coverage_rate` / `branch_coverage_rate`); best single run to date under the *online-attention* strategy variant. *Not yet a stable mean.*

| AUT | Ref. target (≈beat-prior) | Best line% | Best branch% | vs. ref | Notes |
| --- | ---: | ---: | ---: | :---: | --- |
| Realworld | 80.0 | **86.16** | 73.53 | ✔ +6.2 | Exceeds ref; also serves as regression / auth-correctness guard. |
| TimeOff | 60.0 | **62.19** | 49.90 | ✔ +2.2 | Repeatably crosses 60 at ~1h (batch avg 62.03, range 61.93–62.19; 30-min checkpoint ≈55.8). |
| Parabank | 33.0 | **39.25** | 64.71 | ✔ +6.3 | 50-min online-attention run (1598/4071 lines, 651/1006 branches); large jump from the prior ≈20.9 plateau once prerequisite-gated workflows were reached. |
| 4gaBoards | 38.5 | **39.38** | 33.56 | ✔ +0.9 | Just over ref; stability across repeats still to confirm. |
| Gadael | 47.0 | **45.71** | 27.38 | ✘ −1.3 | *Server-source-only* tier; good runs not yet stable. |
| Agilefant | 38.7 | **37.38** | 68.12 | ✘ −1.3 | 60-min online-attention run (4388/11738 lines, 2041/2996 branches); large jump from the prior ≈16.8 mutable-object-loop plateau. |

Reading Table 3: Ariadne **meets or exceeds** the reference on **four of six** AUTs (Realworld, TimeOff, Parabank, 4gaBoards) and is **within ~1.3 pts** on the remaining two (Gadael, Agilefant). The two former plateau cases are the headline result: Parabank moved from a ~12-point deficit to **+6.3 over** reference, and Agilefant from a ~22-point deficit to **within 1.3** — precisely the two AUTs whose bottleneck is *workflow-prerequisite* and *mutable-object-loop* control (Table 2). This is the strongest available evidence for the §3.5 generalized-stagnation-control claim and the resource-dependency thread of §3.3. Agilefant's very high branch (68.1) with moderate line shows the agent now reaches deep decision points; the remaining line gap is the next lever.

**Reproducibility caveat.** These are best single runs; coverage shows meaningful run-to-run variance, so per-configuration means ± CI over the A/B/C grid remain the pending deliverable, along with attribution of each gain to the structural / targeted-planning / stagnation-control components. `[PENDING: repeated A/B/C means ± CI; cross-method (Crawljax/WebRLED/TEMAC) reported figures; confirm online-attention reproducibility on 4gaBoards/Parabank.]`

### 5.2 RQ2 — Module contribution (ablation)

Report A→B→C deltas per AUT, plus single-feature knockouts for structured observer, workflow gate, entity-chain cooling, and auth evidence scoring. Success criterion for B over A: targeted windows produce *net* coverage rather than spending budget on cheap navigation. Success criterion for C over B: fewer wasted targeted windows and recovered workflows without net slowdown. `[PENDING: ablation grid.]`

### 5.3 RQ3 — Generalization across failure modes

The generalization claim is **not** "one fix per AUT worked"; it is "one always-on policy set, with no per-AUT identifiers (§2.3), controls the same failure mode wherever it appears." We test this with a **policy × AUT** cross-tabulation rather than a per-AUT list: for each general policy, report on *how many* AUTs it fired and yielded a benefit, so the evidence is *transfer*, not co-incidence. Per-policy activation metrics: entity-chain / mutable-object cooling (fire count and post-cooling revisit drop on TimeOff *and* Agilefant); modal/shell false-progress detections (4gaBoards and any SPA surface encountered); preserved-then-activated blocked frontiers after a role/auth change (Gadael and any multi-role AUT); producer→consumer resource-dependency reasoning + mutation-aware revisit enabling a previously-blocked consumer (Parabank *and* Agilefant); pre-submit completeness sweeps that turn an "is required" rejection into an accepted submission (Parabank, Agilefant, and any namespaced-field form). A policy that helps on ≥2 heterogeneous AUTs without app-specific configuration is evidence of transfer; a policy that helps on only its single witness AUT would indicate residual case-specificity and is reported as such. `[PENDING: policy × AUT firing/benefit cross-tab.]`

### 5.4 RQ4 — Coverage-comparability impact

Contrast conclusions drawn under naive vs. comparable instrumentation. Concrete illustration already observed: a drifting V8 denominator produced a false 100% on Gadael (49 stmt / 21 br), corrected to a fixed 8,981 stmt / 2,762 br universe — a qualitatively different ranking of "how hard is this AUT." `[PENDING: side-by-side ranking under both instrumentations.]`

### 5.5 RQ5 — Runtime stability

Report premature-termination rate, hard-stop vs. soft-cooldown/resume outcomes, deterministic-rescue success rate, and false-finish recoveries. Preliminary qualitative evidence: replacing hard stops with soft cooldown/resume and adding auth-context reset removed early terminations of authenticated admin hubs. `[PENDING: quantified stability metrics across runs.]`

---

## 6. Related Work

**Crawling and model-based exploration.** Crawljax (state-flow graphs via DOM mutation), fragment/model-guided crawling (FragGen), and search/RL-based exploration (WebExplor) maximize state discovery but lack an explicit task/workflow abstraction and resource-dependency reasoning.

**RL and LLM agents for web testing.** WebRLED applies RL to exploration; TEMAC introduces multi-agent LLM collaboration with coverage-guided task generation and a broad-then-deep phase structure. Ariadne shares the coverage-guided, plan/execute-separated philosophy but differs in (i) making resource dependencies explicit, (ii) triggering deep planning *online and conditionally* rather than as a fixed second phase, and (iii) adding generalized stagnation control as a distinct robustness layer.

**LLM web agents (task completion).** WebArena, Mind2Web, and related agents target task *success* on given instructions rather than *coverage* of an app under test; their grounding and memory ideas inform our structured observer and graph memory, but our objective (maximize comparable coverage under a time budget) and our resource-dependency planning are distinct.

---

## 7. Threats to Validity

- **Construct.** Coverage is a proxy for test quality; we mitigate by reporting branch alongside line and by full-stack merge.
- **Internal.** LLM non-determinism and quota exhaustion can confound attribution; we log model/quota state per run and attribute quota-blocked runs to the structural driver only.
- **External.** Six AUTs plus one internal app; generalization beyond these is not guaranteed. Harness maturity varies, so some AUTs are reported at a lower comparability tier.
- **Reproducibility of comparison.** TEMAC uses a one-hour budget with a phase switch; our strict 30-minute runs are reported separately and are not directly interchangeable with paper numbers.

---

## 8. Conclusion

Ariadne reframes autonomous web-GUI testing from "smarter next-click selection" to **keeping the exploration budget on high-yield workflows and correcting low-yield loops with generalized controls** — with a producer/consumer *resource-dependency thread* as the organizing idea. The framework contributes a structure-grounded, workflow-aware exploration loop, a transferable set of stagnation-control policies grounded in reusable state abstractions, and a comparable full-stack coverage pipeline that protects the validity of the empirical claims. The evaluation plan targets five research questions over the six TEMAC/WebRLED AUTs; completing the paired A/B/C runs under the stated comparability rules is the remaining step to turn this draft's `[PENDING]` cells into results.

---

## References (to complete)

- Chenxu Liu et al. *Temac: Multi-Agent Collaboration for Automated Web GUI Testing.* arXiv:2506.00520, 2025.
- WebRLED — `[cite]`
- Crawljax — Mesbah et al., *Crawling Ajax-based Web Applications through Dynamic Analysis of User Interface State Changes.*
- FragGen / WebExplor — `[cite]`
- WebArena — Zhou et al., 2023. Mind2Web — Deng et al., 2023.
- UI-TARS — `[cite]`

---

### Appendix A. Internal source map (for the authors, remove before submission)

| Paper concept | Implementation anchor |
| --- | --- |
| Four-layer loop | `ARCHITECTURE_FLOW.md`, `main.py` |
| Structured observer | Perception layer; `ENABLE_STRUCTURED_OBSERVER` |
| Sitemap / PlanTree / GraphPlan | `ENABLE_GRAPH_PLAN_CONTEXT`; `SITEMAP_PLANTREE_FLOW.md` |
| Resource pool (producer/consumer) | domain `Resource`/`ResourcePool`; `resource-dependency-chains` |
| Targeted planner + gate | `strategies/targeted_planning.py` (shim: `strategies/temac.py`) |
| Online attention audit (§3.4.1) | `main.py` `_maybe_run_online_attention_audit` / `_online_attention_audit_trigger` / `_apply_online_attention_adjustments`; `ENABLE_ONLINE_ATTENTION_AUDIT`; profile in `parallel_env.py`; log `logs/online_attention_audit_history.json` |
| Verified Probe / Supervisor | `VERIFIED_PROBE_*`; supervisor tool |
| Stagnation control | entity-chain cooling, family demotion, blocked-frontier, auth evidence |
| Coverage comparability | Istanbul merge; fixed-denominator source instrumentation |
