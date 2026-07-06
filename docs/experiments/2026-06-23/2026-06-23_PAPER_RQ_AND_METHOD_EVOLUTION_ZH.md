# 2026-06-23 論文角度的 RQ 與方法演化整理

## 目標

這份筆記的目的不是再記一次修了哪些 bug，而是把目前系統從早期到現在的演化，整理成比較像論文敘事的版本。

核心問題是：

1. 論文的 `RQ` 應該強調什麼
2. 目前做過的演算法與技巧，如何被收斂成幾個有研究價值的方法模組
3. 怎麼避免整篇看起來像「逐 AUT 修補紀錄」

---

## 建議的論文主軸

如果從 paper angle 來看，整篇最值得強調的不是「我們加了很多 heuristic」，而是以下三個主軸：

### 1. Structure-grounded workflow-aware exploration

系統不是只靠 DOM 上的可點元素做盲目擴張，而是逐步加入：

- structured observer：把頁面壓成較穩定的結構化互動摘要
- workflow opportunity detection：辨識哪些互動像是某個流程的下一步
- graph / frontier memory：記住去過哪裡、還有哪些候選路徑值得回頭
- role-aware follow-up：知道不同角色能打開不同功能面
- prerequisite-sensitive action continuation：先完成前置步驟，再銜接後續高價值動作

也就是說，方法的重點是把「局部互動」轉成「可延續的工作流探索」。

### 2. Generalized stagnation control

後期最有研究味道的成果，不是單獨修好某個 AUT，而是把反覆出現的 stuck pattern 抽象成幾類可泛化控制：

- family-level low-yield demotion：同類頁面一直造訪卻沒新收益時，整個 family 一起降權
- entity-chain cooling：同一個 business entity 的 sibling 頁面反覆打轉時，冷卻整條鏈
- modal / shell awareness：辨識只有殼層、彈窗、spinner 或空白 surface 的假進展
- blocked frontier activation：當 role、auth 或前置條件解除後，優先喚醒原本被卡住的高價值目標
- deterministic rescue before LLM rescue：先用可重現規則脫困，再把 LLM 當後備
- auth evidence scoring：用多種正反證據判斷登入是否真的成功

這些都不是單一路徑特例，而是對「低收益循環」做狀態層的控制。

### 3. Comparable and honest coverage evaluation

很多 web exploration 論文容易忽略 coverage instrumentation 的可比性，但這裡反而是很重要的實驗基礎：

- browser 與 server coverage merge：把前端互動與後端邏輯的 coverage 合併起來
- AUT-specific harness normalization：修正不同 AUT 的量測差異，避免不公平比較
- full-app instrumentation correction：補齊原本沒有正確插樁到的模組
- comparable trust tier：標記哪些 coverage 可以公平比較，哪些只能內部參考

這一塊不只是實作細節，而是實驗有效性的前提。

---

## 建議強調的研究問題（RQ）

## RQ1：整體有效性

**RQ1. 我們的方法是否能在多種異質 Web AUT 上，穩定取得比既有方法更高的 coverage？**

這題是主結果題。

適合回答：

- 與 `Crawljax / FragGen / WebExplor / WebRLED / TEMAC-style comparison` 的比較：確認整體方法是否真的比既有系統更強
- 不同 AUT 上的最終 branch / line coverage：確認提升不是只出現在少數 AUT
- coverage-over-time 曲線：確認方法不只終點較高，中途成長也比較穩

這題要講的是：

- 方法整包是否有效
- 效果是否只出現在單一 AUT
- 是否能在 multi-role、form-heavy、workflow-heavy、shell-heavy AUT 上都成立

## RQ2：模組貢獻

**RQ2. 哪些方法模組對 coverage 與穩定性提升最關鍵？**

這題建議用 ablation 回答。

可拆的模組包括：

- structured observer：把頁面整理成可供規劃與判斷的結構化狀態
- workflow opportunity：辨識哪些 action 很可能能推進一條 workflow
- family-local weighting：在目前頁面 family 周邊做較細的權重調整
- role-cycle / role-value：適時切換角色或帳號，打開不同權限與功能面
- probe / supervisor：用額外驗證與監督機制確認候選路徑值不值得深挖
- entity-chain cooling：抑制同一個 business object 周圍的低收益重複探索
- auth evidence scoring：避免把假登入當真登入，或誤殺掉其實有效的 session

這題最重要的價值是避免 reviewer 覺得：

- 只是把所有東西堆上去
- 看不出真正有效的是什麼

## RQ3：泛化能力

**RQ3. generalized stagnation-control strategies 是否能跨不同 AUT 的失效型態泛化，而不是只依賴 AUT-specific hardcode？**

這題其實很值得主打，因為最近的改動已經明顯不是單頁修補，而是在抽象共通失效模式。

可用的 failure mode 例子：

- `Timeoff`：same-entity edit/detail/schedule/absences loop，也就是在同一個使用者物件周圍反覆繞圈
- `4gaboards`：modal / public shell / blank shell 誤導，也就是畫面看似有變化，實際上沒推進 workflow
- `Gadael`：cross-role blocked frontier 與 home bounce，也就是知道該換角色，但切得太晚或切完吃不到保留目標
- `Parabank`：workflow prerequisite 未滿足，也就是前置建立流程沒完成就一直撞後續交易功能
- `Agilefant`：mutable object edit loop，也就是在可編輯物件附近反覆消耗步數

這題若講得好，會把「很多看似零碎的修正」變成「一組 generalized control policies」。

## RQ4：評估可信度

**RQ4. coverage collection 的 comparability 會如何影響方法結論的可信度？**

這題非常值得保留。

因為如果 coverage 蒐集不一致，以下結論都可能失真：

- 哪個方法比較強
- 哪個 AUT 比較難
- 哪個策略真的有效

這題可以拿來強調：

1. 我們不只改進探索方法
2. 也處理了 evaluation validity 的問題

## RQ5：穩定性與提早終止

**RQ5. 我們的方法是否能降低 premature termination、無效救援與假完成，讓探索更穩定持續？**

這題對你也很重要，因為一路上其實做了很多：

- hard stop 改 soft block：避免系統太早直接中止整場 run
- frontier rebuild：當原本 frontier 壞掉或吃乾時，重新從當前頁面生出候選路徑
- deterministic rescue：在沒有 LLM quota 時，仍然能用固定規則做基本脫困
- auth revalidation：當 session 看起來不對時，主動重新確認是否真的掉登入
- role-blocked frontier preservation：先保存目前角色吃不到的高價值目標，等切角色後再優先接回去

這題可以補強「不只是 coverage 高，而是 run quality 比較穩」。

---

## 可直接放進論文的英文版 RQ 草稿

以下是比較像 paper 寫法的版本：

1. `RQ1. To what extent does our workflow-aware exploration framework improve coverage over prior automated web exploration methods across heterogeneous AUTs?`
2. `RQ2. Which framework components contribute most to coverage gains and robustness?`
3. `RQ3. Can generalized stagnation-control strategies transfer across diverse application-specific failure modes without AUT-specific hardcoding?`
4. `RQ4. How does comparable full-stack coverage collection affect the validity of empirical conclusions?`
5. `RQ5. Does the proposed framework improve runtime stability by reducing premature termination and ineffective recovery cycles?`

---

## 方法演化：從早期到現在

這裡建議不要用「日期流水帳」來寫，而是用「能力層次演化」來敘事。

## 第一階段：結構探索基線

這是整個系統最早的骨架，可以視為 baseline backbone。

主要特徵：

- DOM / clickable 掃描
- BFS / frontier-based exploration
- visited / graph memory
- 基本 coverage feedback
- 基本 form interaction

這一階段的限制是：

- 比較像結構性擴張
- 缺少對 workflow continuity 的理解
- 很容易在 detail/edit family 打轉

## 第二階段：結構化頁面理解

接下來開始加入比較像「看懂頁面」的能力。

主要特徵：

- structured observer
- widget / section / role extraction
- form fingerprint
- input awareness
- page state 的結構化摘要

這一層的研究意義是：

- 將 page 從 URL/DOM 平面訊號，提升成結構化互動狀態
- 讓後續 workflow planning 有比較穩的 grounding

## 第三階段：工作流導向探索

這裡開始從單步探索進入 workflow-aware exploration。

主要特徵：

- workflow opportunity detection
- graph plan context
- BDD workflow planner
- targeted follow-up
- state-transition / resource-chain 類型策略
- role-value / role-cycle 的早期整合

關鍵轉變是：

- 系統不只在找下一個可點元素
- 而是在找「有條件依賴的下一步任務」

## 第四階段：防卡住與恢復控制

這一階段是從「能探索」變成「不容易卡死」。

主要特徵：

- stuck-memory
- hard stop 改 soft cooldown/resume
- family-level low-yield demotion
- family-local weighting
- deterministic rescue
- depth probe / verified probe / supervisor
- false-finish recovery
- frontier rebuild from structured observer

這一層很適合在論文中講成：

`robustness layer over workflow-aware exploration`

## 第五階段：更細緻的 generalized stagnation abstraction

這是目前最值得強調的新階段。

重點不再只是「某頁卡住」，而是把卡住抽象成更穩定的狀態單位：

- `family`
- `entity`
- `entity-chain`
- `role-blocked frontier`
- `auth-blocked frontier`
- `modal / shell state`
- `workflow prerequisite gap`

對應策略包括：

- entity-chain yield cooling
- auth evidence scoring
- modal / shell conversion awareness
- blocked frontier activation
- deterministic rescue before LLM rescue
- pre-switch frontier preservation

這一層若寫得好，會讓方法從 heuristic collection 升級成：

`a generalized state-control framework for low-yield web exploration loops`

## 第六階段：coverage comparability

最後一層不是探索演算法本身，但對論文可信度很重要。

主要特徵：

- raw Istanbul merge
- browser + server coverage merge
- AUT-specific harness correction
- comparable coverage policy

這層的意義是：

- 避免 evaluation 被 instrumentation artifact 污染
- 讓不同 AUT 之間的比較更誠實

---

## 從 AUT 問題看泛化抽象

如果 reviewer 問：「這些改動會不會太 case-specific？」  
比較好的回答方式不是逐一辯護，而是把 AUT failure 映射到更高階抽象。

| AUT | 表面問題 | 較高階抽象 | 對應策略 |
| --- | --- | --- | --- |
| Timeoff | edit/schedule/absences 反覆切換 | same-entity low-yield chain | entity-chain cooling |
| 4gaboards | modal / shell / spinner 誤導 | shell-like surface without workflow progress | modal/shell awareness |
| Gadael | home bounce、跨角色 follow-up 太晚 | blocked frontier released by role switch | pre-switch preservation + blocked frontier activation |
| Parabank | 沒前置資料就一直撞交易流程 | unmet workflow prerequisite | prerequisite reasoning |
| Agilefant | edit user/project/iteration 低收益循環 | mutable object neighborhood | mutable object budgeting / chain cooling |

這張表很重要，因為它直接支撐 `RQ3`。

---

## 論文最該避免的敘事

以下這種寫法要盡量避免：

1. 修好 Timeoff
2. 修好 4gaboards
3. 修好 Gadael
4. 再修 Parabank

這樣會讓整篇看起來像 debug diary。

更好的寫法是：

1. 我們觀察到 heterogeneous AUT 會出現不同形式的 exploration collapse
2. 這些 collapse 可被抽象成幾種 generalized failure modes
3. 我們對這些 failure modes 提出對應的 generalized control policy
4. 再用多 AUT 驗證 policy 是否真能泛化

---

## 建議的 contribution claim

如果要把 contribution 收斂成 3 點，我建議這樣寫：

### Contribution 1

提出一個 `structure-grounded, workflow-aware web exploration framework`，能把局部 DOM 互動轉成可延續的 workflow exploration。

### Contribution 2

提出一組 `generalized stagnation-control strategies`，透過 family、entity-chain、role-blocked frontier、shell state 與 prerequisite abstraction，抑制低收益循環並提升跨 AUT 泛化能力。

### Contribution 3

建立一套 `comparable full-stack coverage collection pipeline`，提升 empirical evaluation 的誠實性與可比性。

---

## 建議的實驗章節安排

若以現在材料來看，實驗章節可以這樣排：

1. **Setup**
   - AUT 集合
   - coverage comparability policy
   - metrics

2. **RQ1: Overall effectiveness**
   - 最終 coverage
   - coverage-over-time

3. **RQ2: Ablation**
   - backbone
   - workflow-aware modules
   - stagnation-control modules

4. **RQ3: Generalization across failure modes**
   - Timeoff / 4gaboards / Gadael / Parabank / Agilefant case study

5. **RQ4: Coverage comparability impact**
   - comparable vs non-comparable instrumentation 對結果差異

6. **RQ5: Stability**
   - early exit
   - hard stop vs soft cooldown
   - deterministic rescue effectiveness

---

## 對目前材料的建議定位

若以現在資料來看，我會建議論文最強調以下兩句話：

### 1. 不只是「更聰明地找下一頁」

而是：

`更穩定地把探索維持在高收益工作流上，並在低收益循環出現時用 generalized controls 及時修正。`

### 2. 不只是「覆蓋率比較高」

而是：

`在 coverage 可比的前提下，方法對 heterogeneous AUT 的 workflow collapse 具有更強韌的控制能力。`

---

## 可對應的既有內部紀錄

以下幾份文件很適合之後在寫論文時回頭取材料：

- [2026-05-26_METHOD_VS_TEMAC_README.md](/home/maple/AgentOccam/aiguide_standalone/docs/experiments/2026-05-26/2026-05-26_METHOD_VS_TEMAC_README.md)
- [2026-06-09_COVERAGE_COMPARABILITY_UPGRADE.md](/home/maple/AgentOccam/aiguide_standalone/docs/experiments/2026-06-09/2026-06-09_COVERAGE_COMPARABILITY_UPGRADE.md)
- [2026-06-23_GENERALIZED_STRATEGY_PLAN_ZH.md](/home/maple/AgentOccam/aiguide_standalone/docs/experiments/2026-06-23/2026-06-23_GENERALIZED_STRATEGY_PLAN_ZH.md)
- [2026-06-23_PHASE2_ENTITY_CHAIN_COOLING_ZH.md](/home/maple/AgentOccam/aiguide_standalone/docs/experiments/2026-06-23/2026-06-23_PHASE2_ENTITY_CHAIN_COOLING_ZH.md)
- [2026-06-23_4GA_AGILEFANT_PARABANK_GENERALIZED_STRATEGIES_ZH.md](/home/maple/AgentOccam/aiguide_standalone/docs/experiments/2026-06-23/2026-06-23_4GA_AGILEFANT_PARABANK_GENERALIZED_STRATEGIES_ZH.md)

---

## 目前最推薦的論文 framing

如果要一句話總結目前方法，我會建議這樣描述：

`我們的方法不是單純把 LLM 接到 crawler 上，而是建立一個以結構化頁面理解為基礎、以工作流延續為目標、並以 generalized stagnation control 維持穩定探索的 web exploration framework。`

這句話比「我們修了很多卡住問題」更像論文，也比較能承接你現在真正累積下來的東西。
