# 文件地圖

文件依用途分在 `docs/` 底下三個資料夾，根目錄只留 `README.md`。這份地圖告訴你
**哪些反映現況、哪些是歷史紀錄** —— 兩者都有價值，但用錯會被誤導。

```
README.md              ← 唯一留在根目錄的
docs/
├── DOCS.md            ← 你正在看的這份
├── INSTALL.md
├── RQ_RESULTS.md
├── architecture/  (6)  四層架構與各層說明
├── stage14/       (6)  Stage 14 的完成報告與 Docker 整合（歷史）
├── reference/     (5)  prompt 清單、實驗設計、2026-04 覆蓋率快照（歷史）
├── gadael/             gadael 偵錯史 + 截圖
├── figures/            論文與報告用的圖，附產生腳本
└── experiments/        依日期的實驗紀錄與原始 timeline 資料
```

新接手請照這個順序讀：**README → INSTALL → RQ_RESULTS → ARCHITECTURE**，
其餘按需要查。

---

## 現況（會持續更新，可信）

| 文件 | 內容 | 何時該讀 |
|---|---|---|
| [README.md](../README.md) | 裝環境 → 設 key → 開 launcher → 指令 → 讀結果 | 第一份 |
| [INSTALL.md](INSTALL.md) | 安裝細節、手動安裝、Docker/AUT、疑難排解 | 裝不起來時 |
| [RQ_RESULTS.md](RQ_RESULTS.md) | RQ1/RQ3 的數據之書。**論文引用以此為準** | 要引用數字時 |
| [docs/gadael/gadeal_improve_idea.md](gadael/gadeal_improve_idea.md) | gadael 的完整偵錯史：病因、五層修法、被推翻的假設 | 想理解「為什麼這樣改」 |
| [experiments/README.md](../experiments/README.md) | 69 支一次性實驗腳本的分類索引 | 想知道某個數字怎麼量的 |
| [docs/README.md](README.md) | 依日期排列的實驗紀錄索引 | 查某天做了什麼 |

## 架構參考（寫於 2026-07 之前，結構仍成立，細節可能落後）

| 文件 | 內容 |
|---|---|
| [ARCHITECTURE.md](architecture/ARCHITECTURE.md) | 系統架構總說明（2219 行，最完整的一份） |
| [ARCHITECTURE_FLOW.md](architecture/ARCHITECTURE_FLOW.md) | 架構流程圖（Mermaid） |
| [PERCEPTION_ANALYSIS_LAYER.md](architecture/PERCEPTION_ANALYSIS_LAYER.md) | 感知與分析層 |
| [DECISION_EXECUTION_LAYER.md](architecture/DECISION_EXECUTION_LAYER.md) | 決策與執行層 |
| [FEEDBACK_EVALUATION_LAYER.md](architecture/FEEDBACK_EVALUATION_LAYER.md) | 回饋與評估層 |
| [SITEMAP_PLANTREE_FLOW.md](architecture/SITEMAP_PLANTREE_FLOW.md) | Sitemap 與 PlanTree 的關係 |
| [AGENT_PROMPTS_INVENTORY.md](reference/AGENT_PROMPTS_INVENTORY.md) | Prompt 清單 |
| [AGENT_PROMPTS_INVENTORY_BY_STAGES.md](reference/AGENT_PROMPTS_INVENTORY_BY_STAGES.md) | Prompt 依階段分類 |
| [RESEARCH_EXPERIMENTS.md](reference/RESEARCH_EXPERIMENTS.md) | 實驗設計 |

> ⚠️ 這些寫於 2026-07 之前。四層架構與資料流仍然正確，但**個別函式名與旗標可能已改**。
> 看到具體的函式或環境變數，請以程式碼為準再確認一次 —— 本輪就有多個規則的實際位置
> 與文件描述不同（詳見 gadeal_improve_idea.md 第 0 節的方法論教訓）。

## 歷史紀錄（凍結，勿當現況）

| 文件 | 為什麼保留 |
|---|---|
| [COVERAGE_REPORT_20260414.md](reference/COVERAGE_REPORT_20260414.md) | 2026-04 的覆蓋率快照。**AUT 是 phpMyAdmin/Petclinic/Faveo/NodeBB，不是現在的六個** |
| [STAGE14_COMPLETION_REPORT.md](stage14/STAGE14_COMPLETION_REPORT.md) | Stage 14 完成報告 |
| [STAGE14_FINAL_RELEASE.md](stage14/STAGE14_FINAL_RELEASE.md) | Stage 14 發布報告 |
| [STAGE14_PLAYWRIGHT_AUDITOR.md](stage14/STAGE14_PLAYWRIGHT_AUDITOR.md) | PlaywrightAuditor 雙路信號判定 |
| [STAGE14_DOCKER_INTEGRATION_SUMMARY.md](stage14/STAGE14_DOCKER_INTEGRATION_SUMMARY.md) | Docker 整合實作摘要 |
| [DOCKER_INTEGRATION_INDEX.md](stage14/DOCKER_INTEGRATION_INDEX.md) | Docker 整合索引 |
| [DOCKER_INTEGRATION_MANIFEST.md](stage14/DOCKER_INTEGRATION_MANIFEST.md) | Docker 整合清單 |
| [PROMPTS_USED.md](reference/PROMPTS_USED.md) | 某次會話用過的 prompt |

---

## 交接時最容易踩的三個坑

**1. 覆蓋率的口徑比數字重要。** headline 百分比算的是**全部**被插樁的檔案，而那經常
不是你要的數字。gadael 的前端 bundle 佔 33,361 句裡的 24,056 句；4gaboards 剛好相反。
比較任何數字之前先跑 `python scripts/coverage_scope_table.py`，它會印 full /
server-source / reachable 三種口徑。

**2. 這個目錄自己是一個 git repo。** `aiguide_standalone/` 巢狀在 `AgentOccam/` 裡但
有自己的 `.git`，remote 是 `covweb`（CovWebAgent）與 `origin`（Ariadne）。
**在外層 `AgentOccam` commit 不會進到這個專案。**

**3. 改東西之前，先確認它在失敗的那一輪裡真的有被執行。** 本輪有六次修正都修在
「該輪根本沒跑到的程式碼」上。做法是去 log 裡數那個機制觸發了幾次 —— 如果是 0，
再合理的修法也不會有效。這是 `gadeal_improve_idea.md` 第 0 節的核心教訓。
