# 自然探索 workflow PO：接點實作與驗收方法

本輪依 `result.txt` 的缺口實作。驗收仍要求自然探索、實際候選、獨立結果、正常規劃器重用；測試 fixture、JSON 檔案或資料庫增加都不能單獨代表通過。

## Approach

1. **在實際操作邊界收集來源。** `core/workflow_capture.py` 在啟用 automatic runtime 的 page 上追蹤 Page、Frame、Locator、ElementHandle，以及鍵盤與滑鼠的策略呼叫。巢狀呼叫去重；driver 指令和 fill_many 各執行一次。支援的動作編入來源；無法表示的操作成為明確邊界。子 frame 操作不跨接到主 frame workflow。
2. **補上策略 JavaScript。** `core/workflow_journal.py` 僅在 evaluate 呼叫期間收集 click、keydown 和原生 input/textarea/select value setter。原始值只供記憶體內比對，傳入模型／落盤的是 allowlist 結構與雜湊身份。唯讀 evaluate 不新增來源動作。這不是任意 JavaScript 的完整語義解譯器；不支援的動作、溢位、換文件或執行失敗終止候選。
3. **以觀察到的互動範圍串接子任務。** 使用 form、dialog、aria-modal，或含實際輸入與按鈕的局部祖先。保留「開啟彈窗同時換頁」的開啟步驟；一般導航則切斷範圍。提交後最多等待一秒的實際寫入回應，避免最後一步在下一次 observe 前結束而漏記。
4. **從已見過的讀取來源取得新基準。** 同來源 SPA 換頁保留有界讀取目錄，跨來源清空。每次候選／完整重播開始前，重讀已觀察 GET；同一路徑的不同 JSON array 共用回應，最多四個 GET。結果仍須一次成功 POST、唯一新 ID、參數及提交／ownership 欄位全部吻合。沒有資料庫或業務專用 reader 注入爬蟲。無法核對的提交選項不略過。
5. **由正常規劃路徑使用方法。** 既有明確任務優先，之後 `main._reason_and_act` 可選擇目前可見、唯一可綁定、具讀取基準的已學方法，建立 PlanTree 節點探索一般文字輸入變化。每個方法最多兩次這類機會：受控資格驗證及之後的變化重用；失敗後停止此自動機會。另有普通指令前綴匹配：已執行的來源、目標與下一個提交唯一吻合時，只執行剩餘步驟，不重做先前操作。輸入來自現行策略，或通用文字變化政策，不來自模型的可執行程式碼。
6. **以交叉證據驗收。** 驗收器核對普通 planner 的 selection 記錄、repository reuse history、同一 replay trace 的成功操作及涵蓋整段流程的獨立 business evidence。首次驗證不計重用；僅增加 successes 數字或指定腳本呼叫 replay 不通過。

## 授權與範圍

觀察仍以 `PO_AUTO_WORKFLOW_ENABLED=1` 選擇啟用，預設關閉。自動重播另外要求 `PO_AUTO_REPLAY_ORIGIN` 完整吻合當前 origin，並具 `PO_AUTO_REPLAY_ISOLATED=1` 或 `PO_AUTO_REPLAY_AUTHORIZED=1`。單純啟用生成不授權寫入重播。評測 runner 在自己建立的隔離 AUT 設定 origin 與 isolated permit，沒有指定功能、selector、route seed 或 PO 名稱。

目前自動結果證據仍限於可獨立重讀的單次 JSON POST 建立；不代表 PATCH、DELETE、登入、改密碼或所有 agent 配置都已自動支援。LLM 的命名是註解，實際用途與成功判斷來自來源操作及獨立讀取。若模型只產生通用名稱，不能據此宣稱已正確理解業務功能。

## 重現

```bash
source ~/key.sh
# 若本機使用模型專屬變數，只在執行環境對應 backend 變數：
export OPENAI_API_KEY="$OPENAI_API_KEY_gpt_4o_mini"
.venv/bin/python -m experiments.crawler_po.run \
  --output /tmp/natural-workflow-new --steps 60 --minutes 5 --port 3462
```

預設兩個資訊條件從相同資料庫快照開始，使用空白 PO 與知識輸出。`--profile browser-observed` 只用於診斷，不能充作兩條件比較。驗收細節及本輪結果由實際 run 的 `result.json` 與獨立 acceptance 摘要提供。

最終結果見 [自然探索端到端驗收](workflow_evidence/20261207-natural-integration/README.md)：browser-observed 通過，DOM-only 未通過；241 項回歸通過。

## 多功能探索與驗收（2026-12-07 後續）

`strategies/observed_exploration.py` 在 automatic runtime 已啟用、當前 origin 與
明確 replay permit 吻合時，於整頁相似度／路徑冷卻之前，嘗試實際可見的通用
Add／Create／New 控制項，以及只有一個非敏感文字欄位和唯一提交按鈕的局部表單。
沒有指定業務名稱、selector、route 或成功事實。每個控制項身分及表單結構有一次
嘗試預算；提交按鈕不作新入口。嘗試記錄在操作前建立，例外或部分效果後不補交。
首次資格驗證與重用仍由既有正常規劃路徑、grounding、獨立 observed GET 完成。

`experiments/crawler_po/acceptance.py` 現在至少要求兩種不同的結果 collection
建立功能。每種分別核對自然來源生成、正常 planner 的首次受控驗證、同一 context
下時間較後的成功重用、獨立 receipt 和涵蓋全段操作的 business evidence。
同一 collection 的多個 PO／不同模型名稱不增加功能數；首次驗證不算重用。

最終本機實測、逐功能 trace、拒絕原因與限制見根目錄 `result.txt` 追加紀錄及
`results/autonomous-po-multifunction-20261207-02/`。此策略不宣稱支援所有表單；
Board 缺少可讀回選項及 PATCH 更新仍維持拒絕，沒有為了驗收略過未知欄位。
