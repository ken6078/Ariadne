# TimeOff And Gadael Run Results - 2026-05-25

## Experiment Context

This batch uses the current structured-observer / graph-plan / supervisor-oriented launcher flow. TimeOff retains its stable Istanbul denominator. Gadael is the first run after replacing the invalid V8 dynamic denominator with fixed Node server source instrumentation.

## TimeOff Results

Metric cells are `line / branch` coverage percentages. All three runs use the same fixed denominator: `2698` statements and `1036` branch outcomes.

| Run | 15 min | 30 min | 45 min | 60 min | Final |
| --- | ---: | ---: | ---: | ---: | ---: |
| `20260525_1455_timeoff_62m_62-48` | `48.78 / 35.81` | `55.34 / 42.28` | `58.67 / 44.50` | `61.42 / 47.59` | `61.93 / 47.68` |
| `20260525_1622_timeoff` | `48.78 / 35.81` | `56.04 / 43.73` | `60.27 / 46.53` | `61.97 / 47.78` | `61.97 / 47.78` |
| `20260525_2223_timeoff` | `48.78 / 35.81` | `56.04 / 43.73` | `60.45 / 47.01` | `62.19 / 49.61` | `62.19 / 49.61` |

### Reproducibility Summary

| Checkpoint | Mean Line | Line Range | Mean Branch | Branch Range |
| --- | ---: | ---: | ---: | ---: |
| 30 min | `55.81` | `55.34 - 56.04` | `43.25` | `42.28 - 43.73` |
| 45 min | `59.80` | `58.67 - 60.45` | `46.01` | `44.50 - 47.01` |
| 60 min | `61.86` | `61.42 - 62.19` | `48.33` | `47.59 - 49.61` |
| Final | `62.03` | `61.93 - 62.19` | `48.36` | `47.68 - 49.61` |

### TimeOff Reading

- The latest run is the strongest of the three: `1678 / 2698` statements and `514 / 1036` branch outcomes, or `62.19 / 49.61`.
- The 30-minute result is stable around `56%` line coverage. The path to `60%+` occurs during the second half of the one-hour run, and is reproduced across all three runs.
- The latest run continued to gain late: it rose from `61.19 / 47.59` near minute 58 to `62.19 / 49.61` near minute 59.
- The final stop at about 60 minutes is expected: the watchdog terminated at the configured time budget and saved final coverage.
- The gain cannot currently be credited to targeted LLM task planning. For all three runs, `targeted_tasks_summary.json` records `0` generated and `0` executed tasks with `0` targeted coverage delta. The retained logs for `20260525_1622` and `20260525_2223` explicitly report OpenAI `429` with `code=insufficient_quota`, indicating exhausted API/billing quota rather than a single prompt exceeding its context length. The `20260525_1455` run has no retained runtime log, so its LLM failure cause cannot be confirmed. Because other advanced features were enabled, these results should be described as the full configured system's result, not a structural-only ablation.

## Gadael Result

| Run | Runtime | Final Line / Branch | Denominator | Validity |
| --- | ---: | ---: | ---: | --- |
| `20260525_1622_gadael_2m_100-48` | about `2 min` | `100.00 / 47.62` | `49 / 21` | Invalid: old dynamic V8 denominator |
| `20260525_2223_gadael_13m_6-6` | `13m31s` | `5.85 / 5.87` | `8981 / 2762` | Valid fixed server-source metric, incomplete exploration run |

### Why Gadael Became Low

The drop from `100%` to `5.85%` is mostly a measurement correction, not a sudden collapse. The prior V8 collector counted only script ranges loaded during the run. Source instrumentation now includes `250` Node server source files from the beginning, including unvisited code, so the denominator is stable and much larger.

The new run also proves the bootstrap path is functional: it passed login and reached authenticated routes such as admin invitation, request, compulsory-leave, and invitation-list pages.

### Why This Run Is Still Not Good

- It was configured for `60` minutes but accepted exploration completion after only `13m31s`.
- The agent became concentrated on `#/admin/invitation-edit`; the same form state was revisited roughly `100` times.
- The stuck-path report records four timeouts, mostly on the invitation-edit route, including repeated `url`-argument errors observed on that path.
- False-DONE protection rejected premature stopping `48` times, then exhausted its cap and allowed the run to exit while coverage was still only `5.85%`.
- LLM recovery and diagnosis were unavailable due to quota `429`, so Supervisor and rescue paths did not provide meaningful redirection.

### Interpretation And Next Priority

Gadael's current number is now honest for **Node server source only**, but it is not yet a fair performance result because the exploration ended early. The next Gadael fix should target scheduling and termination, not the coverage collector:

1. Do not accept DONE at low coverage merely because false-DONE retry count is exhausted while substantial time remains.
2. Force a family escape or route diversification after repeated no-gain visits to an authenticated form such as `admin/invitation-edit`.
3. Keep Gadael results labelled `server-source-only` until Angular browser coverage is collected or the TEMAC measurement scope is confirmed.
