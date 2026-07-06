# 2026-06-12 Generalized Downweighting Design

## Why this exists

Recent 4gaBoards runs show the same failure pattern in several different forms:

- sibling pages with small URL differences consume many steps
- loop-breaker / LLM rescue actions can bypass normal frontier downweighting
- some clicks look "successful" because they executed, but they do not produce
  a state transition, URL transition, or measurable business progress
- idle / rescue / BFS can each carry slightly different local heuristics and
  accidentally fight each other

The goal of this design is to define one generalized, outcome-driven
downweighting policy that can be shared across BFS, idle, dead-end recovery,
LLM rescue, and P46 loop-breaking.


## Design goals

1. Penalize repeated low-yield behavior without hard-coding AUT-specific routes.
2. Prefer evidence from outcomes over assumptions from URL shape alone.
3. Apply the same policy across navigation, click, idle, and rescue paths.
4. Avoid over-pruning pages that still contain real workflow potential.
5. Make all penalties soft, decaying, and reversible.


## Non-goals

- Permanent blacklisting of route families purely from one bad run
- AUT-specific rules such as "4ga `/projects/:id` is always low value"
- Replacing the existing workflow/page/family scoring stack


## Core principle

We should downweight a target because it repeatedly fails to create progress,
not because it merely looks similar.

Similarity is only a supporting signal. The real trigger is repeated
low-outcome behavior.


## Shared model

Every candidate action or target should be judged by a common structure:

`priority = potential - repetition_cost - no_outcome_cost + breakout_bonus`

Where:

- `potential`
  - URL actionability
  - workflow hints on the target element
  - page-level recent productive signals
  - unfinished workflow score

- `repetition_cost`
  - revisiting the same state signature
  - revisiting the same page cluster with many sibling URLs
  - repeated actions on the same selector / action family
  - repeated movement inside the same similarity family

- `no_outcome_cost`
  - no URL transition
  - no state-signature transition
  - repeated zero line/branch delta
  - repeated no-business-target outcomes
  - repeated pseudo-form / low-yield outcomes

- `breakout_bonus`
  - actionable form present
  - submit/save/create/edit/invite/upload/open-modal intent
  - recent post-submit success on this page or close sibling
  - unfinished workflow on this concrete page


## Evidence hierarchy

Downweighting should trust signals in this order:

1. Transition evidence
   - URL changed
   - state signature changed
   - new graph state

2. Black-box outcome evidence
   - line/branch gain
   - business target found
   - post-submit success

3. Repetition evidence
   - state revisits
   - family similarity pressure
   - page cluster sibling explosion

4. Surface hints
   - selector text
   - CRUD intent
   - route actionability hints

This means a strong positive outcome should override a negative similarity hint.


## Levels of downweighting

Downweighting should happen at multiple levels, with different speeds.

### 1. Element-level

Fastest reaction. Used for repeated no-op clicks.

Examples:

- same selector clicked multiple times with no transition
- same button opens nothing
- same menu item leaves the state unchanged

Action:

- failure memory hit
- target-level cooldown


### 2. Concrete page-level

Used when one exact page instance stalls repeatedly.

Examples:

- `/projects/123/settings` keeps producing no progress
- a specific form page gets re-opened without advancing

Action:

- page-level score penalty
- optional unfinished-workflow release
- page demotion if repeated and stale


### 3. Page-cluster-level

Used when many URLs are different, but the DOM abstraction is basically the same.

Examples:

- several `/projects/:id` pages share the same content shell
- multiple near-duplicate detail pages show the same no-form no-transition behavior

Action:

- cluster-based repeat penalty
- representative sampling
- cap scan budget for sibling links


### 4. Similarity-family-level

Slowest and most conservative. Used only when repeated low-yield behavior is
seen across multiple siblings.

Examples:

- `/projects/:id`
- `/boards/:id`
- `/settings/*` families that repeatedly fail to create business progress

Action:

- soft family cooldown
- family score drag
- rescue / BFS / idle all see the same reduced priority


## Guardrails

### Guardrail 1: Never use one signal alone

Family similarity alone is too coarse.

A family-level penalty should require at least:

- repeated visits or repeated sibling coverage
- low yield or no business targets
- stale or absent positive signals


### Guardrail 2: Preserve live workflow pages

Do not aggressively downweight a page if any of these are true:

- recent actionable form hits
- recent submit-intent hits
- recent business target hits
- recent post-submit success
- unfinished workflow score > 0


### Guardrail 3: Distinguish exploration repeat from workflow continuation

Revisiting a page can still be productive if it is part of:

- fill -> submit follow-through
- modal open -> fill -> save
- post-create verification
- state transition revisit

These should get reduced or zero repetition penalty.


### Guardrail 4: Downweight should scale with stall

Early in a run:

- use soft penalties only

After several stalled steps:

- strengthen page/cluster/family drag
- apply stricter loop-breaker filtering


### Guardrail 5: Soft and decaying penalties only

Penalties should decay over steps and be cleared by success.

Recovery path:

- transition happened
- coverage moved
- business target found
- submit success captured


## What counts as a "successful" action

This must be explicit, because false success is a major source of loops.

### Click success

A click should count as successful only if one of the following happens:

- URL changes
- state signature changes
- a new graph state is observed
- API / modal / form follow-up creates a new actionable state

If a click merely executes but leaves the same state, it should be recorded as:

- `no_transition`
- target-level failure memory
- small negative business signal on the current page/family


### Navigate success

A navigation should count as successful only if it reaches a page that is not:

- the same low-yield family under active cooldown
- a demoted workflow page
- a stale sibling page with no live-work evidence


### Wait success

`wait` should not count as a breakthrough action by itself.

It may support another action, but it should not mark a rescue plan as productive.


## Shared policy contract across subsystems

The following subsystems should consume the same downweighting policy:

- BFS frontier ranking
- idle element filtering and sorting
- dead-end recovery target ranking
- LLM rescue navigation gating
- P46 loop-breaker click gating
- action failure memory / cooldowns

If one subsystem can bypass the policy, loops reappear through that path.


## Recommended scoring rules

### Family drag should increase when:

- `recent_visits` is high
- `recent_similar_hits` is high
- `recent_low_yield_hits` is high
- `recent_no_business_target_hits` is high
- recent positive signals are stale or absent

### Cluster drag should increase when:

- `distinct_urls` is large
- `recent_low_yield_hits > recent_yield_hits`
- many sibling URLs map to the same abstraction with little change

### Element drag should increase when:

- repeated click has no transition
- selector/action family already failed
- current page family is cooled
- selector has weak breakout signal

### Breakout bonus should increase when:

- selector or text suggests submit/save/create/edit/invite/upload
- modal/dialog opener exists
- page has live workflow signals
- concrete page has unfinished-workflow score


## Rollout plan

### Phase 1: Honest success accounting

Goal:

- stop counting non-transition click executions as success

Expected impact:

- rescue loops become visible and self-penalizing


### Phase 2: Shared element/page/cluster penalties

Goal:

- unify repeated no-transition and repeated low-yield penalties across idle,
  LLM rescue, and loop-breaker

Expected impact:

- fewer fake breakouts
- less selector thrashing


### Phase 3: Family-level soft cooldown with breakout exceptions

Goal:

- reduce sibling loops without killing real workflows

Expected impact:

- fewer `/x/:id` treadmill loops
- better redirection into productive routes


### Phase 4: Outcome-aware rescue success criteria

Goal:

- rescue plans should only count as productive when they truly produce
  a transition or downstream opportunity

Expected impact:

- P46 / LLM rescue stops declaring victory too early


## Metrics to watch

### Positive metrics

- fewer repeated state signatures in P46 windows
- fewer identical-selector retries inside stalled families
- lower ratio of distinct sibling URLs with zero gain
- more rescue attempts that end in a real state transition

### Negative metrics to guard against

- missing true create/edit/save flows
- over-cooling settings/admin pages that still contain forms
- reducing exploration breadth too early in the run


## Concrete acceptance criteria

We should consider this design successful if:

1. repeated no-transition clicks get suppressed after 1-2 failures
2. sibling page loops are reduced without route-name hard-coding
3. idle / BFS / P46 / LLM rescue all show comparable low-yield decisions
4. pages with real form/workflow evidence are still explored
5. launcher logs become easier to explain from the recorded scores


## Current implementation status vs design

Already present in some form:

- action failure memory
- page/workflow scoring
- page cluster abstraction
- similarity-family throttling
- idle workflow signal ranking
- small-variation frontier penalty
- LLM click "no transition" failure recording

Still missing or incomplete:

- `wait` not counted as success in rescue plans
- stronger shared breakout validation after rescue actions
- explicit business-target / no-transition feedback loop into P46 rescue ranking
- a unified per-action outcome object that every strategy can consume


## Recommended next implementation order

1. Make `wait` non-productive in LLM/P46 plan accounting.
2. Add shared "rescue action outcome" classification:
   - transitioned
   - same_state
   - same_family_breakout_failed
   - business_signal_found
3. Feed that outcome into failure memory and family/page stats.
4. Tighten family cooldown escape rules using live-work evidence.
5. Add launcher-visible diagnostics for:
   - low-yield family
   - no-transition click
   - cluster sibling penalty


## Short version

The generalized rule is:

"Downweight repeated low-outcome behavior at the element, page, cluster, and
family levels; keep penalties soft and reversible; and never let a click count
as success unless it creates a real transition or business signal."
