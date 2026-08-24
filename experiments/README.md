# experiments/

一次性的實驗腳本，依主題分資料夾。**它們不是 pipeline 的一部分** —— 程式碼裡沒有任何地方
import 或呼叫它們。保留的理由是：每一支都記錄了文件或論文裡某個數字**是在什麼條件下量到的**。

多數腳本寫死了絕對路徑 `BASE=`，並假設 `output_runs/` 已經有資料，所以請把它們當成
「當時跑了什麼」的紀錄，而不是拿來直接重跑的工具。

真正被程式碼呼叫的腳本留在上一層：`setup_env.sh`、`run_aiguide_python.sh`、
`run_ablation.sh`、`run_full_on.sh`、`batch_run.sh`、`clear.sh`。

## 資料夾

| 資料夾 | 支數 | 內容 |
|---|---:|---|
| [`all-auts/`](./all-auts/) | 5 | 一次驅動多個 AUT 的批次執行器，以及執行中的監看腳本。 |
| [`navigation-fixes/`](./navigation-fixes/) | 7 | 2026-08 的五層導覽修法驗證：hash 路由、選單展開、連結收割、選單去重、EXPORT 語意目標。每支的檔頭寫著該輪要證明什麼、對照組是誰。 |
| [`paper-rq/`](./paper-rq/) | 10 | 論文 RQ 與消融批次：關掉單一策略再跑，量它的貢獻。 |
| [`per-aut/faveo/`](./per-aut/faveo/) | 2 | faveo 的一次性調查（早期 AUT，已不在六應用比較組內）。 |
| [`per-aut/gadael/`](./per-aut/gadael/) | 20 | gadael 的一次性調查 —— 全專案最多，因為它是覆蓋率最難推動的 AUT（請假精靈、hash 路由、點開才存在的選單）。 |
| [`per-aut/nodebb/`](./per-aut/nodebb/) | 2 | nodebb 的一次性調查（早期 AUT，已不在六應用比較組內）。 |
| [`per-aut/parabank/`](./per-aut/parabank/) | 4 | parabank 的一次性調查，主要是資源鏈與重複量測。 |
| [`per-aut/timeoff/`](./per-aut/timeoff/) | 5 | timeoff 的一次性調查，多與早停與登入彈跳迴圈有關。 |
| [`repeat-measurement/`](./repeat-measurement/) | 14 | n=2/n=3 的重複量測。論文裡任何帶平均與 spread 的數字都出自這裡。 |

## `all-auts/`

| 日期 | 腳本 | 用途 |
|---|---|---|
| 2026-08-24 | `test_all_auts.sh` | ============================================================================ |
| 2026-08-24 | `run_parallel_headless_120_60_30.sh` | ============================================================================ |
| 2026-08-24 | `run_parallel_auts.sh` | ============================================================================ |
| 2026-08-24 | `run_broad.sh` | One-key launch for the online-attention variants. Sources key.sh so the LLM key is |
| 2026-08-24 | `monitor.sh` | Quick coverage + progress snapshot for the current run |

## `navigation-fixes/`

| 日期 | 腳本 | 用途 |
|---|---|---|
| 2026-08-24 | `verify_settle_speedup.sh` | Does dropping the unreachable networkidle wait actually buy steps? |
| 2026-08-24 | `verify_menu_reveal_60m.sh` | Is the 30-minute result budget-bound rather than ineffective? |
| 2026-08-24 | `verify_menu_reveal.sh` | Does opening navigation menus actually reach the routes that were unreachable? |
| 2026-08-24 | `verify_harvest_fix.sh` | Does queueing what a revealed menu contains beat relying on luck? |
| 2026-08-24 | `verify_frontier_rank.sh` | Measure, do not assume: what actually outranks a never-entered feature area? |
| 2026-08-24 | `verify_export_fix_2.sh` | Does the export fix pay off where the export code is NOT already covered? |
| 2026-08-24 | `verify_export_fix.sh` | Causal check for the export/download fix, on the one AUT where the blocker was |

## `paper-rq/`

| 日期 | 腳本 | 用途 |
|---|---|---|
| 2026-08-24 | `rq3_rerun.sh` | RQ3 re-run: the stochastically-stalled rounds. timeoff r2/r3 got stuck (~17 pages); |
| 2026-08-24 | `rq3_batch.sh` | RQ3 n=3 completion: chained AFTER the RQ1-A parabank batch. Brings every RQ3 AUT |
| 2026-08-24 | `rq1_repeat_parabank.sh` | RQ1 "A": parabank n=3 repeats (the ±4pp-variance AUT) to pin the noise-band deltas. |
| 2026-08-24 | `rq1_ablation_batch.sh` | RQ1 ablation full matrix: waits for VSCode to exit, then runs baselines + single- |
| 2026-08-24 | `audit_rerun.sh` | Re-run of the two groups that failed on the os-NameError bug (now fixed): |
| 2026-08-24 | `audit_final_run.sh` | Valid attention-audit single-factor test (using the AGENT_LAUNCHER_ENV_OVERRIDE patch) |
| 2026-08-24 | `ablation_par_run.sh` | N-lane parallel scheduler (N read from output_runs/.max_lanes each loop, default 2). |
| 2026-08-24 | `ablation_audit_run.sh` | Attention-audit isolation — runs AFTER ablation_B_run.sh (PID-based wait) drains. |
| 2026-08-24 | `ablation_B_run.sh` | Ablation B (single-factor removal) — 1 repeat, online-attention base, parabank + agilefant. |
| 2026-08-24 | `ablation_AC_run.sh` | Focused Ablation A (2x2 profiles) + Ablation C (policy x AUT) — 1 rep each. |

## `per-aut/faveo/`

| 日期 | 腳本 | 用途 |
|---|---|---|
| 2026-08-24 | `run_faveo_deep.sh` | Faveo 30-min headed deep audit with LLM enabled |
| 2026-08-24 | `launch_headed_faveo.sh` | Quick headed-mode launch for Faveo testing (30 steps max) |

## `per-aut/gadael/`

| 日期 | 腳本 | 用途 |
|---|---|---|
| 2026-08-24 | `watch_and_run_gadael.sh` | Wait for VSCode to fully exit, then run the Gadael datepicker-fix confirmation run. |
| 2026-08-24 | `gadael_withdomain_watcher.sh` | 關鍵：AUTH_BOOTSTRAP=1 + DOMAIN_BOOTSTRAP=1 (預設可登入 account 使用者)，不再關掉 |
| 2026-08-24 | `gadael_timing.sh` | Short instrumented gadael run: STEP_TIMING=1 logs per-op ms (wait/html/text/nodes/LLM) so we |
| 2026-08-24 | `gadael_recipefix_60m.sh` | 驗證 absence-workflow 修正後的穩定值（type fix + timeline recipe），60 分鐘 n=1。 |
| 2026-08-24 | `gadael_reauth.sh` | gadael account-session fix: ROLE_SCOPE_REAUTH — when a protected page collapses to a login |
| 2026-08-24 | `gadael_prevent.sh` | gadael PREVENTIVE session fix: role-cycle WITHIN one user (account,manager -> both are |
| 2026-08-24 | `gadael_opencreate.sh` | Test: gadael's highest-value action is open_create on a fresh entity-edit form (+11.6% line |
| 2026-08-24 | `gadael_nowait.sh` | gadael step-speed fix: the ~30s/step was 100% the networkidle wait (5000ms timeout hit |
| 2026-08-24 | `gadael_memfix.sh` | gadael OOM root cause: the browser-recycle rebuild (_recover_browser_session force_rebuild |
| 2026-08-24 | `gadael_logoutfix_watcher.sh` | — |
| 2026-08-24 | `gadael_generic_60m.sh` | 驗證「零 AUT 專屬硬編碼」：ENABLE_AUT_SPECIFIC_RECIPES 不設（預設 0）， |
| 2026-08-24 | `gadael_fixfinal_watcher.sh` | — |
| 2026-08-24 | `gadael_domainfix.sh` | ROOT CAUSE of gadael's ~43 ceiling: the domain bootstrap (leave rights/renewal/calendars) |
| 2026-08-24 | `gadael_dehardcode_rerun.sh` | 補跑 gadael：全 AUT 驗證裡只有它兩次都被腳本問題打斷，其餘五個數據有效。 |
| 2026-08-24 | `gadael_ctxfix.sh` | gadael session-collapse ROOT fix: the context-refresh coverage trick (hard_reset_context) |
| 2026-08-24 | `gadael_clean.sh` | gadael CLEAN validation: (1) domain bootstrap now runs IN-PROCESS before exploration |
| 2026-08-24 | `gadael_cdp.sh` | gadael memory fix v2: CDP in-place JS-heap purge (Memory.forciblyPurgeJavaScriptMemory) |
| 2026-08-24 | `gadael_adminonly.sh` | gadael ADMIN-ONLY test: disable role-cycling (ROLE_CYCLE_DISABLE_OVERRIDE=1) so the agent |
| 2026-08-24 | `gadael_adminfocus.sh` | Test the user's insight: the old memory-capped runs hit 47% in 6 steps / 49% total by staying |
| 2026-08-24 | `gadael_120min.sh` | ============================================================================= |

## `per-aut/nodebb/`

| 日期 | 腳本 | 用途 |
|---|---|---|
| 2026-08-24 | `run_nodebb_audit.sh` | Full-on run against NodeBB (2h exploration + 30min DeepAudit) |
| 2026-08-24 | `run_nodebb.sh` | Full-on ablation run against NodeBB (with Istanbul coverage) |

## `per-aut/parabank/`

| 日期 | 腳本 | 用途 |
|---|---|---|
| 2026-08-24 | `parabank_sweepfix.sh` | parabank fix v2: (1) DynSelect-coerced real account seeded into resource pool (billpay |
| 2026-08-24 | `parabank_dynseed.sh` | parabank reuse-break fix: a reference <select> (#fromAccountId) exposes real account |
| 2026-08-24 | `parabank_chains.sh` | parabank variance root cause = producer->consumer ordering: transaction forms need REAL |
| 2026-08-24 | `parabank_acctfix.sh` | Validate the parabank ACCOUNT-harvest fix: parabank's account numbers live only in generic |

## `per-aut/timeoff/`

| 日期 | 腳本 | 用途 |
|---|---|---|
| 2026-08-24 | `timeoff_loginfix_n2.sh` | Validate the LOGIN-LOOP fix (form_success_detector: URL-move override + skip |
| 2026-08-24 | `timeoff_floorfix_n2.sh` | Validate the stability fix on timeoff: |
| 2026-08-24 | `timeoff_bouncefix_n2.sh` | Validate the POST-AUTH LOGIN-BOUNCE fix. Root cause of timeoff instability: |
| 2026-08-24 | `run_timeoff_audit.sh` | Full-on ablation run against TimeOff (2h exploration + 30min DeepAudit) |
| 2026-08-24 | `run_timeoff.sh` | Full-on ablation run against TimeOff (with Istanbul coverage) |

## `repeat-measurement/`

| 日期 | 腳本 | 用途 |
|---|---|---|
| 2026-08-24 | `timeoff_n3_fixed.sh` | timeoff n=3 with the stuck-form-escape fix + role-cycle off, on a fresh machine. |
| 2026-08-24 | `timeoff_maxstep_validation.sh` | Login bounce is fixed (1 login/run, verified) and timeoff is now stable, but runs hit |
| 2026-08-24 | `timeoff_fresh_n3.sh` | timeoff n=3 on a FRESH machine: waits for VSCode to close (frees RAM/CPU so each |
| 2026-08-24 | `timeoff_final_validation.sh` | FINAL validation of the login-bounce fix (session_established-gated dead-target guard): |
| 2026-08-24 | `timeoff_final_n3.sh` | Two more timeoff rounds with role-cycle disabled (ROLE_CYCLE_DISABLE_OVERRIDE=1) |
| 2026-08-24 | `strongest_validation.sh` | "Strongest-config" top-up so every AUT sits stably near its max, then final 6-AUT avg. |
| 2026-08-24 | `n3_topup.sh` | Top up to n=3 per AUT (realworld/4gaboards/agilefant/gadael were n=2), then emit a CSV of |
| 2026-08-24 | `gadael_n3_60m.sh` | Make the gadael number citable: n=3, 60 minutes, with all five navigation fixes. |
| 2026-08-24 | `baseline_3x_run.sh` | 2 more clean online-attention reps (parabank+agilefant) to complete a 3x mean with |
| 2026-08-24 | `b34_retest_run.sh` | B3 (family-local) + B4 (role-cycle) re-test via AGENT_LAUNCHER_ENV_FORCE (last-mile force). |
| 2026-08-24 | `all_aut_validation.sh` | Full 6-AUT re-validation after the global login-fix changes (form_success_detector, |
| 2026-08-24 | `all_aut_n3_r3.sh` | 去硬編碼後的全 AUT n=3 量測（六應用 × 3 輪 × 60 分鐘）。 |
| 2026-08-24 | `all_aut_n3.sh` | 去硬編碼後的全 AUT n=3 量測（六應用 × 3 輪 × 60 分鐘）。 |
| 2026-08-24 | `all_aut_dehardcode_validation.sh` | 去硬編碼後的全 AUT 回歸驗證（n=1，六個應用各跑一次 60 分鐘）。 |
