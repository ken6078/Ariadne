# 我們的方法與 TEMAC 比較 README - 2026-05-26

## 文件目的

這份文件整理目前 `aiguide_standalone` 與 TEMAC 的共同想法、真正不同的控制流程，以及後續實驗應如何公平比較。本文將三件事分開：

- **TEMAC 論文所報告的方法**：以論文與 arXiv 摘要為準。
- **我們已實作的方法**：以目前程式、launcher 設定與執行紀錄為準。
- **尚待驗證的能力**：不能因為介面或程式碼存在，就當作已造成覆蓋率提升。

註：本專案仍保留 [strategies/temac.py](../../../strategies/temac.py) 這個歷史模組名稱，代表其中有受 TEMAC 啟發的 targeted planning 元件，不代表目前系統是 TEMAC 的完整重現。

## 一頁摘要

| 面向 | TEMAC 論文方法 | 我們目前方法 | 判讀 |
| --- | --- | --- | --- |
| 主要目標 | 用多代理執行複雜功能以提升 coverage | 用結構式探索加上可選的深挖工具提升 coverage | 目標相同 |
| 基本探索 | 先執行既有 AWGT 廣泛探索 state | BFS/frontier 與 family 優先策略持續主導 | 概念相近，驅動器不同 |
| 進入深挖時機 | coverage stagnation 後建立知識庫並轉向 LLM agents | live opportunity score / probe / supervisor 條件式啟用 | 我們較線上、較保守 |
| 規劃輸入 | 已發現狀態、轉移、coverage gap、domain knowledge | WebGraph/PlanTree/GraphPlan、structured widgets、low-coverage files | 資訊類型高度相似 |
| 任務執行 | specialized LLM agents 尋找並執行未覆蓋功能 | targeted planner + live grounding/micro repair；未觸發時仍由 BFS 執行 | 我們不是固定二階段 |
| 推理模型 | 四個 LLM agents 使用 `GPT-4o`；Executor actor 使用 `UI-TARS` | launcher 比較預設設為 `gpt-4o`；動作定位仍使用 structured observer/widget grounding | 僅對齊 planner LLM，未重現 actor |
| 狀態驗證/修復 | 論文重點為 agent 協作完成深層任務 | 另有 Verified Probe 與 Supervisor 工具、冷卻與拒絕規則 | 我們多了一層防失焦設計 |
| 評估口徑 | 六個 open-source AUT 的平均 code coverage | TimeOff 已可公平量測；Gadael 目前為 server-source-only；其他仍在 onboarding | 現階段不能直接聲稱同口徑 |

## 相同之處

1. **Coverage-guided 而非只靠盲目點擊。**
   TEMAC 以未覆蓋功能驅動後段任務；我們也蒐集 per-file coverage 並將低覆蓋檔案提供給 targeted task generator。

2. **先取得結構或歷史，再嘗試深層 workflow。**
   TEMAC 先廣泛探索並形成 knowledge base；我們以 WebGraph/PlanTree/GraphPlan 和 action/family 歷史作為深挖上下文。

3. **語義任務與 GUI 執行分開。**
   TEMAC 的 LLM agents 負責推導未覆蓋功能與執行任務；我們的 targeted planner 生成意圖，再由 structured observer / widget grounding 將意圖落到當前頁面元件。

4. **需要用執行後的 coverage 回饋判斷價值。**
   我們已在 targeted task 執行前後收集 coverage delta，能辨認 task 是否真的帶來新覆蓋，而不是只有頁面變化。

## 關鍵差異

| 決策層 | TEMAC | 我們目前已實作 | 影響 |
| --- | --- | --- | --- |
| 流程控制 | 探索停滯後轉入知識整理與多代理深挖 | BFS/frontier 一直運行，只有符合 opportunity 條件才暫時開 task window | 我們較省 LLM 成本，但可能錯過需連續投入的 workflow |
| 知識使用方式 | knowledge base 是後段 agents 的主要輸入 | 圖結構與 live widget context 是線上工作記憶 | 我們較即時，但記憶可能不夠凝聚成完整業務任務 |
| Target selection | 根據未覆蓋功能推導目標 | 同樣提供 bottom-50 low-coverage files，但加入 local family、nav rejection、workflow gate | 防止浪費時間，同時可能過度過濾 |
| Grounding | 論文以 agents 執行目標功能 | 我們明確使用 DOM/role/text/selector 結構訊號，以及 live micro re-plan/repair | 這是我們對 GUI 執行穩定性的主要強化 |
| 驗證工具 | 以完成 deeper states 與 coverage 成果評估 | Probe/Supervisor 可獨立驗證、修復與冷卻無收益嘗試 | 需要消融，否則不知道工具成本是否值得 |
| 計時方式 | 需依論文 protocol 重現後才可對比 | 目前 planning、probe、supervisor 時間都計入 run budget | 30 分鐘結果尤其不能直接類比論文 |

## 目前元件對照

| TEMAC 概念 | 我們的元件或證據 | 狀態 |
| --- | --- | --- |
| Broad exploration | BFS/frontier、family/frontier policy | 已存在，仍是主要 coverage 來源 |
| State/transition knowledge | WebGraph、PlanTree、GraphPlan context | 已存在，作為線上記憶 |
| Coverage-gap task generation | [strategies/temac.py](../../../strategies/temac.py) 的 reviser 與 bottom-50 coverage 輸入 | 已存在，成效待證 |
| Targeted task execution | widget grounding、live micro planner、micro repair | 已存在，受 gate/filter 控制 |
| Opportunity switch | `ENABLE_TARGETED_OPPORTUNITY_TRIGGER` 與 workflow gate | 已存在，不等於固定 TEMAC phase switch |
| Action validation/recovery | Verified Probe、Supervisor tool | 我們的擴充，需獨立消融 |
| Measurement harness | Istanbul-compatible collector；Gadael `0.1.4` fixed source instrumentation | TimeOff 可比較，Gadael 已對齊公開版本但仍僅 scoped metric |

## 已觀察結果與不能過度解讀的地方

### TimeOff

[2026-05-25 結果](../2026-05-25/2026-05-25_TIMEOFF_GADAEL_RUN_RESULTS.md) 的三次一小時 run，final line coverage 平均為 `62.03%`，範圍 `61.93% - 62.19%`；30 分鐘時平均為 `55.81%`。

這代表**該批完整設定**在 TimeOff 的一小時結果可重複跨過 `60%`；它不是關閉所有進階機制後的 structural-only baseline。三份 `agent_status.json` 與 `targeted_tasks_summary.json` 都顯示 targeted window 曾被啟動，但 `tasks_generated=0`、`tasks_executed=0`、coverage delta 為 `0`，因此**不能將這個提升歸功於 TEMAC 式 targeted task planning**。`20260525_1622` 與 `20260525_2223` 保存的 runtime log 明確記錄 OpenAI `429` / `insufficient_quota`，表示 API 額度或 billing quota 不足，而不是單次 prompt 的 context token 過長；`20260525_1455` 因未保存 runtime log，無法確認是否相同原因。

### 模型對齊更新 - 2026-05-26

TEMAC 論文描述其四個 LLM agents 使用 `GPT-4o`，Executor 的操作 actor 另使用 `UI-TARS`。本專案的 parallel launcher 現在將比較實驗預設模型設為 `gpt-4o`，並保留 `gpt-4o-mini` 作為低成本 smoke run 選項；ablation runner 也會尊重 launcher 傳入的模型，不再固定覆寫成 mini。

這項修改只消除 planner LLM 層級的一項不公平。現有系統仍以結構觀察、widget grounding 與 graph memory 執行動作，未引入 UI-TARS，因此不能宣稱完整重現 TEMAC 的 agent stack。

### Gadael

Gadael 原先 `100%` 是動態 V8 分母造成的假象。第一版 source instrumentation 跑在 Docker Hub `master-16` image 上，後來確認該 image 內版本其實是 `0.0.9`，其固定 Node server 分母為 `8981` statements / `2762` branches。hash-route 修復後的一小時舊 image run 到達 `10.81% / 10.39%`，說明 route family 問題確實影響廣度，但該數字仍不是 TEMAC 記載的 `0.1.4` subject。

05-26 起 launcher 會以 checksum-verified npm `gadael@0.1.4` source 建置 image。隔離 smoke 驗證的固定 denominator 為 `9305` statements / `2893` branches，且已修正缺少 `CALLBACK_URL` 與 SMTP sink 導致 invitation workflow 永久失敗的問題。`20260526_2009_gadael_15m_7-7` 是第一個 version-aligned 短跑結果，為 `7.18% / 7.12%`；它確認量測與 invitation runtime 已可用，但揭露成功建立後被錯誤導回 create/edit form，以及 LLM/task navigator 繞過 low-yield cooldown 的 replay loops。修正 guard 後，`20260527_1616_gadael_1m_2-3` 又曝露 authenticated `#/home` 誤沿用 pre-auth cooldown，使已成功登入的管理 hub 在 step `10` 提早耗盡。現已新增 auth-context reset，在認證成功時重新開放 landing route 掃描，仍待下一次 run 驗證 coverage 影響。因目前只蒐集 server source，所有 Gadael 數字仍必須標示為 `server-source-only`，不能直接視為 TEMAC/Crawljax paper-equivalent coverage。

## 公平比較規則

1. 使用同一 AUT、同一 coverage scope 與固定 denominator；server-only 和 whole-app 結果不得混算。
2. 若要對 TEMAC 報告結果作主張，應重現其實驗時間設定與重複次數；我們的嚴格 30 分鐘跑法應單獨報告。
3. 每次保留 feature flags、LLM model/quota 狀態、bootstrap 帳號流程與 coverage checkpoint。
4. 若 targeted planning、probe 或 supervisor 沒有實際觸發或被 quota 阻擋，結果只能歸因於基礎探索流程。
5. NodeBB 可用來開發策略，但不應混入 TEMAC 六個 AUT 的 paper-comparison 平均值。

## 下一輪消融建議

| 組別 | 啟用機制 | 想回答的問題 |
| --- | --- | --- |
| A: Structural baseline | BFS/frontier + structured observer + graph memory；關閉 targeted/probe/supervisor | 結構式探索本身可達到多少 coverage |
| B: Targeted planning | A + opportunity trigger + workflow gate + live grounding | TEMAC 啟發的 task window 是否帶來淨增益 |
| C: Validation/recovery | B + Verified Probe + Supervisor | 修復工具是否提升成功 workflow，而非拖慢探索 |

優先在 TimeOff 做 A/B/C 三次重複測試；Gadael 已完成成功表單 replay 與 auth-context cooldown 污染的程式修正，需先重跑確認登入後能進入 admin routes、distinct routes 與 coverage 是否改善，再加入同一比較表。

## 來源與相關文件

- TEMAC 原始論文：Chenxu Liu et al., *Temac: Multi-Agent Collaboration for Automated Web GUI Testing*, arXiv:2506.00520, submitted 2025-05-31. <https://arxiv.org/abs/2506.00520>
- [TEMAC Reference Experiment Log](../../TEMAC_REFERENCE_EXPERIMENT_LOG.md)：我們歷次功能與 run 判讀。
- [TEMAC AUT Onboarding Notes](../../TEMAC_AUT_ONBOARDING.md)：AUT、collector 與 metric scope 狀態。
- [TimeOff And Gadael Run Results - 2026-05-25](../2026-05-25/2026-05-25_TIMEOFF_GADAEL_RUN_RESULTS.md)：目前最近一批具體數據。

TEMAC 的高層流程與論文成果以原始論文摘要為來源；本文對我們元件的映射及 Gadael/TimeOff 判讀，則是根據本地程式與實驗記錄整理。
