# 3-State Machine Flowchart (v2 - Rule Failure Threshold)

## Overview

The agent uses a reactive 3-state machine (RULE -> LLM_DIAGNOSIS -> ABANDON).
LLM is only triggered after the rule engine has genuinely tried and failed
(`rule_fail_count >= _SM_RULE_FAIL_THRESHOLD`, default=2).

```mermaid
flowchart TB
    START([Agent Start]) --> INIT[Initialize AgentContext<br/>sm_phase = RULE<br/>rule_fail_count = 0]
    INIT --> LOOP{Step Loop<br/>step < MAX_STEPS<br/>& !timeout}

    LOOP -->|Each Step| OBSERVE[Observe State<br/>browser.observe_state]
    OBSERVE --> PERCEIVE[Perceive Page<br/>PagePerceptor.perceive]
    PERCEIVE --> COVERAGE[Track Coverage<br/>_track_coverage / _update_coverage_stall]
    COVERAGE --> RULE_ACT

    subgraph RULE_MODE["RULE MODE default"]
        direction TB
        RULE_ACT[_reason_and_act] --> DEAD_END{Dead End?<br/>3+ no-progress}
        DEAD_END -->|Yes| LLM_DIAG_INLINE[_try_llm_diagnosis<br/>inline fallback]
        DEAD_END -->|No| CHECK_POST[_check_post_submit<br/>ISP / InputAwareness]
        LLM_DIAG_INLINE -->|Fail| RECOVERY[_recover_from_dead_end<br/>backtrack / goto unvisited]
        CHECK_POST --> FORM_FILL{Fillable Form?}
        FORM_FILL -->|Yes| HANDLE_FORM[_handle_generic_form]
        FORM_FILL -->|No| CHECKBOX[_handle_checkbox_only_form]

        subgraph FORM_DETAIL["Form Filling Pipeline"]
            direction TB
            HANDLE_FORM --> LLM_CLASSIFY{LLM_CLASSIFY?}
            LLM_CLASSIFY -->|Yes| CLASSIFY_BATCH[classify_fields_batch]
            LLM_CLASSIFY -->|No| SKIP_CLASSIFY[Manual classify]
            CLASSIFY_BATCH --> LLM_FILL_CHECK{LLM_FILL?}
            SKIP_CLASSIFY --> LLM_FILL_CHECK
            LLM_FILL_CHECK -->|Yes| GEN_VALUES[generate_form_values]
            LLM_FILL_CHECK -->|No| RULE_VALUES[ResourcePool + SyntheticData]
            GEN_VALUES --> ISM_CHECK{ISM constraint?}
            RULE_VALUES --> ISM_CHECK
            ISM_CHECK -->|Yes| ADAPTIVE_VAL[ISM adaptive value]
            ISM_CHECK -->|No| FINAL_VAL[Use LLM/Rule value]
            ADAPTIVE_VAL --> FILL_MANY[fill_many<br/>select uses selectOption]
            FINAL_VAL --> FILL_MANY
            FILL_MANY --> INPUT_DIFF[Input Awareness diff]
            INPUT_DIFF --> SUBMIT[click SUBMIT]
        end

        SUBMIT --> DIFF_VERDICT{DiffVerdict?}
        DIFF_VERDICT -->|SUCCESS| NEW_PAGE[New page]
        DIFF_VERDICT -->|INPUT_ERROR| INPUT_ERR[Record error]
        DIFF_VERDICT -->|FAILED| FAIL_ERR[Record error]

        CHECKBOX --> MULTI_SEC[Multi-Section Forms]
        MULTI_SEC --> CONTROLS[Test Controls]
        CONTROLS --> EXPLORE{Deep Mode?}
        EXPLORE -->|No| NAV_LINKS[_handle_exploration]
        EXPLORE -->|Yes| IDLE[_handle_idle_strategy]
        NAV_LINKS -->|All explored| IDLE
    end

    INPUT_ERR --> TRACK_FAIL
    FAIL_ERR --> TRACK_FAIL
    NEW_PAGE --> RESET_FAIL[rule_fail_count = 0]
    LLM_DIAG_INLINE -->|Success| RESET_FAIL

    TRACK_FAIL[rule_fail_count += 1<br/>log to rule_fail_log]
    TRACK_FAIL --> CHECK_THRESHOLD{rule_fail_count<br/>ge THRESHOLD=2?}
    CHECK_THRESHOLD -->|No| BACK_TO_LOOP[Stay in RULE]
    CHECK_THRESHOLD -->|Yes| CHECK_TRIGGER

    RESET_FAIL --> BACK_TO_LOOP

    CHECK_TRIGGER{_check_llm_triggers<br/>INPUT_ERROR or<br/>SAME_URL_STUCK or<br/>ERROR_TOAST}
    CHECK_TRIGGER -->|Trigger| ENTER_LLM
    CHECK_TRIGGER -->|None| BACK_TO_LOOP

    BACK_TO_LOOP --> STALL_CHECK{Stall ge EARLY_TERM?}
    STALL_CHECK -->|Yes| FINAL_OUTPUT
    STALL_CHECK -->|No| LOOP

    ENTER_LLM[RULE to LLM_DIAGNOSIS<br/>seed with rule_fail_log]

    subgraph LLM_MODE["LLM_DIAGNOSIS MODE"]
        direction TB
        ENTER_LLM --> GATHER[_gather_llm_context<br/>+ rule_failure_log]
        GATHER --> PROMPT[build_diagnostic_prompt<br/>causal reasoning injection]
        PROMPT --> LLM_CALL[diagnose_reactive<br/>primary + alternatives]
        LLM_CALL --> EXEC_PRIMARY[Execute primary<br/>select uses selectOption]
        EXEC_PRIMARY --> STATE_CHANGE{New state?}
        STATE_CHANGE -->|Yes| LLM_SUCCESS[Success to RULE<br/>rule_fail_count=0]
        STATE_CHANGE -->|No| TRY_ALT[Try alternatives]
        TRY_ALT --> ALT_STATE{New state?}
        ALT_STATE -->|Yes| LLM_SUCCESS
        ALT_STATE -->|No| RECORD_FAIL_LLM[Record failure]
        RECORD_FAIL_LLM --> BUMP[attempt++]
        BUMP --> MAX_CHECK{attempt ge 2?}
        MAX_CHECK -->|Yes| ENTER_ABANDON
        MAX_CHECK -->|No| LOOP
    end

    LLM_SUCCESS --> LOOP

    subgraph ABANDON_MODE["ABANDON MODE"]
        direction TB
        ENTER_ABANDON[to ABANDON] --> MARK_DEAD[Mark DEAD_END]
        MARK_DEAD --> RESET_SM[Reset ALL counters<br/>rule_fail_count=0]
        RESET_SM --> BACKTRACK{Back OK?}
        BACKTRACK -->|Yes| ABANDON_DONE[to RULE]
        BACKTRACK -->|No| FIND_UNEXPLORED[Find unexplored]
        FIND_UNEXPLORED -->|Found| NAV_UNEX[Navigate there]
        FIND_UNEXPLORED -->|None| NAV_HOME[Navigate root]
        NAV_UNEX --> ABANDON_DONE
        NAV_HOME --> ABANDON_DONE
    end

    ABANDON_DONE --> LOOP
    FINAL_OUTPUT --> END([END])

    classDef ruleStyle fill:#d4edda,stroke:#28a745,color:#000
    classDef llmStyle fill:#fff3cd,stroke:#ffc107,color:#000
    classDef abandonStyle fill:#f8d7da,stroke:#dc3545,color:#000
    classDef triggerStyle fill:#e2e3ff,stroke:#6f42c1,color:#000
    classDef failTrack fill:#ffeaa7,stroke:#fdcb6e,color:#000

    class RULE_ACT,DEAD_END,CHECK_POST,FORM_FILL,HANDLE_FORM,CHECKBOX,MULTI_SEC,CONTROLS,EXPLORE,NAV_LINKS,IDLE,RECOVERY,LLM_DIAG_INLINE,DIFF_VERDICT,NEW_PAGE,INPUT_ERR,FAIL_ERR,SUBMIT ruleStyle
    class GATHER,PROMPT,LLM_CALL,EXEC_PRIMARY,STATE_CHANGE,TRY_ALT,ALT_STATE,RECORD_FAIL_LLM,BUMP,MAX_CHECK,LLM_SUCCESS,ENTER_LLM llmStyle
    class ENTER_ABANDON,MARK_DEAD,RESET_SM,BACKTRACK,FIND_UNEXPLORED,NAV_UNEX,NAV_HOME,ABANDON_DONE abandonStyle
    class CHECK_TRIGGER triggerStyle
    class TRACK_FAIL,CHECK_THRESHOLD,RESET_FAIL failTrack
```

## State Transitions

| From | To | Condition |
|---|---|---|
| **RULE** | **LLM_DIAGNOSIS** | `rule_fail_count >= THRESHOLD` AND (`INPUT_ERROR` or `SAME_URL_STUCK>=3` or `ERROR_TOAST`) |
| **LLM_DIAGNOSIS** | **RULE** | Primary or alternative attempt produces new state (resets `rule_fail_count`) |
| **LLM_DIAGNOSIS** | **ABANDON** | `attempt_count >= 2` (all attempts failed) |
| **ABANDON** | **RULE** | After marking DEAD_END + backtrack (resets `rule_fail_count`) |

## Rule Failure Threshold (Key Design)

The LLM is NOT triggered on the first error. Instead:

1. After each rule engine action, the agent tracks whether the state changed.
2. If the state did not change (same `state_hash`), `rule_fail_count` increments.
3. Each failure is logged to `rule_fail_log` with the action taken and error feedback.
4. Only when `rule_fail_count >= _SM_RULE_FAIL_THRESHOLD` (default: 2, env: `SM_RULE_FAIL_THRESHOLD`) does `_check_llm_triggers()` activate.
5. If the state changes successfully, `rule_fail_count` resets to 0.

This ensures the rule engine gets a fair chance to recover (credential rotation, ISM adaptive retry) before the LLM is called.

## Causal Reasoning

When the LLM finally activates, it receives:

1. **`failure_history`**: Seeded with the full `rule_fail_log`, showing what the rule engine tried.
2. **`rule_failure_log`**: Detailed per-step log with actions and error feedback.

The prompt (`build_diagnostic_prompt`) instructs the LLM to:
- Analyse WHY the rule engine failed (root cause analysis)
- Check for unsatisfied prerequisites (e.g., must create account before using it)
- Identify contradictions between rule engine assumptions and actual page state
- Propose a novel strategy that does not repeat any failed attempt

## Trigger Details

| Trigger | Detection | Guard |
|---|---|---|
| `INPUT_ERROR` | `len(error_feedback) > sm_last_error_count` | `rule_fail_count >= THRESHOLD` |
| `SAME_URL_STUCK` | `sm_consecutive_same_url >= 3` | `rule_fail_count >= THRESHOLD` |
| `ERROR_TOAST` | `scan_error_containers()` returns alerts | `rule_fail_count >= THRESHOLD` |

## Form Filling Pipeline (Rule Mode)

Priority order for field values:
1. **LLM_FILL** (`generate_form_values`) - batch generates all values
2. **InputStrategyManager** - constraint-aware adaptive retry
3. **ResourcePool + SyntheticDataGenerator** - rule-based fallback

Select elements use `selectOption` instead of `fill` to avoid Playwright crashes.
