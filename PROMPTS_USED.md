# 本次會話使用的 Prompt 清單

## 主要 Prompt（時間順序）

### 1. 架構圖請求（初始）
```
請把目前 aiguide_standalone 的整個程式碼架構流程整理成一個 mermaid
```
**目的**: 高層次架構圖  
**產物**: `ARCHITECTURE_FLOW.md` (Version 1: 高層 → Version 2: 學術風格)

---

### 2. 各層深度文檔請求
```
請進一步詳細說明 Perception & Analysis Layer，包含 mermaid 圖表、中文解說，以及 login 案例
```
**目的**: Perception 層級的詳細文檔與範例  
**產物**: `PERCEPTION_ANALYSIS_LAYER.md`

---

### 3. Sitemap vs Plantree 對比
```
詳細解釋 Sitemap 與 Plantree 的差異與協同，提供大規模例子與案例研究
```
**目的**: 雙記憶結構的文檔化  
**產物**: `SITEMAP_PLANTREE_FLOW.md`

---

### 4. Decision & Execution 層級
```
文檔化決策與執行層級，包含控制器邏輯、規則 vs LLM 路徑、動作規劃與執行
```
**目的**: 決策邏輯與執行流程  
**產物**: `DECISION_EXECUTION_LAYER.md`

---

### 5. Feedback & Evaluation 層級
```
文檔化回饋與評估層級，包含覆蓋率檢查、記憶更新、歷史重放、結果聚合
```
**目的**: 回饋機制與狀態更新  
**產物**: `FEEDBACK_EVALUATION_LAYER.md`

---

### 6. 研究背景與緒論
```
請編寫研究背景與中文學術風格的緒論，包含研究動機、現狀問題與本工作的貢獻
```
**目的**: 研究論文基礎章節  
**產物**: 在各層文檔中嵌入；緒論、背景、RQs

---

### 7. 研究問題與假設
```
請提出 6–8 個具體的研究問題 (RQ)，並針對每一個提出假設
```
**目的**: 實驗設計的導向  
**產物**: RQ1–RQ6 文檔化於各個層級文檔中

---

### 8. 實驗設計
```
先整理並設計實驗放到 MD
```
**目的**: 可執行的實驗計畫  
**產物**: `RESEARCH_EXPERIMENTS.md`
- AUT 選擇清單
- 度量定義
- 樣本大小建議
- 執行流程與命令範例
- 統計分析方法
- 消融研究計畫

---

### 9. 結論
```
請先幫我寫一份結論
```
**目的**: 研究工作的總結  
**內容**: 
- 主要貢獻
- 預期實驗驗證
- 限制與未來工作

---

### 10. 本清單
```
可以在整理一下我用了哪些 prompt 媽
```
**目的**: 整理回顧所有 prompt  
**產物**: 本文件 (`PROMPTS_USED.md`)

---

## Prompt 分類

### 按功能領域
1. **架構與設計** (1–5): 模組、層級、資料流
2. **研究論文** (6–9): 緒論、背景、RQs、實驗、結論
3. **文檔管理** (10): 清單與回顧

### 按產出類型
- **Mermaid 圖表**: ARCHITECTURE_FLOW.md, PERCEPTION_ANALYSIS_LAYER.md, DECISION_EXECUTION_LAYER.md, FEEDBACK_EVALUATION_LAYER.md, SITEMAP_PLANTREE_FLOW.md
- **中文學術文本**: 各層文檔、緒論、背景、RQs、實驗設計、結論
- **JSON/設定範例**: site_map.json 引用、plan_tree.json 結構

---

## 後續可用 Prompt 建議

如果需要進一步工作，以下 prompt 可考慮：
- `請把所有 MD 文檔合併並精修成一份學位論文初稿`
- `請為實驗設計編寫執行腳本 (run_experiment.sh, analysis.py)`
- `請生成統計分析與視覺化範本 (matplotlib/seaborn)`
- `請為每個 AUT 編寫測試自動化工作流`
- `請檢查所有文檔的引用一致性與學術規範`

