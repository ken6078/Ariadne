# 改進重點與結果（整理）

## 目標
- 解決 Xdebug 對於 branch coverage 的問題
- 將 Nest coverage 格式成功轉換成 line 與 branch 的格式
- 改善 dead-end 處理，採用黑名單制以降低 LLM 與演算法在無解連結上的消耗
- 強化成功判定，不再只以「畫面沒報錯」視為成功
- 提升 NodeBB 覆蓋率並縮短驗證時間

---

## 主要變動

### 1) Coverage 格式轉換
- 支援將 Nest/其他 coverage 輸出轉換為 line 與 branch 格式，確保不同工具的一致性。

### 2) Dead-end 處理：黑名單策略
- 問題：原本對 dead-end 的處理不足，容易被重複的 leaf page 干擾，造成無效重試與 loop。
- 改動：引入黑名單制（temporary blacklist）
  - 對於確定為 dead-end 或長期低產出的連結，加入 blacklist；在 cooldown 期間忽略這些連結。
  - Blacklist 判定不依賴 coverage 數值是否變動，而是基於「無法解決的連結」或持續的 failure signals。
- 效果：降低 LLM 在無用目標上的推理次數，減少重複無效驗證。

### 3) 成功判定收緊
- 不再只以「畫面沒有報錯」視為成功。
- 對需要嚴格驗證的 workflow page：檢查提交值是否真實出現在下一頁面上（例如：輸入 `user: andy`，下一頁必須能看到 `andy` 的資料）
  - 若驗證失敗，交由 LLM 補判或做更深層檢查。
- 不會把假成功寫進 graph，也不會為了驗證而做重複反覆的無效嘗試。

### 4) 介面與觀測
- 在 UI 中新增「總行數（total lines）」展示，便於快速比較 runs。

### 5) 覆蓋率突破策略
- 當覆蓋率停滯時，優先尋找尚未成功填寫（submit 成功）的 input page 作為突破點。

---

## 成果（NodeBB 範例）
- Before: Line ~53% / Branch ~30.8%
- After: Line 67.2% / Branch 32.5%（之前最高紀錄 ~60%，本次短測 40 分鐘內已超越）
- 時間：由 3 小時縮短為約 40 分鐘的短跑即可達到更高覆蓋（可能尚未飽和）

---

## DATA（待補）
- Faveo
- phpMyAdmin

---

## TODO / 下一步
1. 測試新功能：讓 agent 學習新元件的互動方式（可在 WUT 上測試）
   - 若 agent 遇到不會互動的元件，能請 LLM 教它如何互動，並將互動方式記憶下來（memory/skill）。
2. 支援更多 Java 專案（JFreeChart、Joda-Time 等）及格式變化處理
   - 例如日期格式差異（`2026/04/22` vs `22/04/2026`）的動態適配：若欄位有預設值，應以該格式為主動態調整輸入格式。
3. 自動將重複動作封裝成 skill（prototype 已存在，需要確認與完善）
4. 補充 DATA 與更完整的 benchmarking runs（Faveo、phpMyAdmin 等）

---

## 測試建議
- 小範圍短跑（40 分鐘）先驗證是否能達到更高 coverage
- 長跑（3 小時）確認穩定性與是否到飽和點
- AB 測試：有無 blacklist / strict success-check 的差異

---

## 註記
- 成功判定收緊會讓某些舊有的 "成功" 被標為失敗：需同步更新 graph 與 coverage history 的過去 run 標記（或保留舊版本作對照）。
- LLM 補判應作為 fallback，而非一開始就強制呼叫，避免額外成本。