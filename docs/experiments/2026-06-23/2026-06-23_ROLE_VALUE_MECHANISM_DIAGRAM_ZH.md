# 2026-06-23 Role-Value / Role-Cycle 機制圖解

## 目標

這份文件把目前 `role-value` / `role-cycle` 的核心流程整理成 md 圖，方便之後：

1. 寫論文方法章
2. 寫研究日誌
3. 跟別人解釋目前 role 機制到底怎麼運作

重點不是「卡住就切帳號」，而是：

- 先在目前角色探索
- 從成功 workflow 中提煉 cross-role 線索
- 把目前吃不到的 frontier 保存起來
- 在時機成熟時評估切換價值
- 切換後立刻兌現 preserved frontier

---

## 一句話版

`role-value` 的本質是：  
**把多角色探索從「盲目切帳號」改成「先累積跨角色 backlog，再根據 backlog 價值決定是否切換，並在切換後立刻啟動被保存的目標」。**

---

## 主流程圖

```mermaid
flowchart TD
    A[目前角色下正常探索] --> B[某次 workflow / reflection 產生新 target]
    B --> C{目前角色能不能直接吃這個 target?}

    C -->|可以| D[直接回灌 BFS / frontier]
    C -->|不行| E[標記為 cross-role target]

    E --> F[寫入 role-blocked frontier]
    F --> G[累積 role backlog / workflow todo / graph hint]

    G --> H[role-value scoring]
    H --> I{score 是否超過 threshold?}

    I -->|否| J[維持當前角色繼續探索]
    I -->|是| K{guard 是否允許切換?}

    K -->|否，但 cross-role backlog 很強| L[backlog override]
    K -->|否| J
    K -->|是| M[執行 role switch]
    L --> M

    M --> N{切換成功?}
    N -->|否| O[嘗試 restore 原角色]
    N -->|是| P[切到新角色 landing page]

    P --> Q[把 preserved targets 重新塞入 frontier]
    Q --> R[立即 activate 最有價值的 preserved target]
    R --> S[以新角色繼續探索]
```

---

## 切換判斷圖

這張圖只看「何時切」。

```mermaid
flowchart TD
    A[候選 role] --> B[計算 score]

    B --> C1[cross-role followups]
    B --> C2[workflow todos]
    B --> C3[graph frontier hints]
    B --> C4[role-blocked frontier]
    B --> C5[stall bonus]
    B --> C6[same-role penalty]

    C1 --> D[彙總分數與 reasons]
    C2 --> D
    C3 --> D
    C4 --> D
    C5 --> D
    C6 --> D

    D --> E{score >= threshold?}
    E -->|否| F[不切，留在原角色]
    E -->|是| G{是否滿足 min_step / min_elapsed / min_stall / dwell guard?}

    G -->|是| H[允許切換]
    G -->|否| I{cross-role signal 是否很強?}
    I -->|否| F
    I -->|是| J[使用 backlog override 提前切換]
```

---

## 切換後變現圖

這張圖只看「切了之後有沒有真的吃到值」。

```mermaid
flowchart TD
    A[role switch 成功] --> B[reset exploration state]
    B --> C[navigate 到新角色 landing]
    C --> D[enqueue value targets]
    D --> E[依 preserved target 排序]

    E --> F1[role_blocked_frontier 優先]
    E --> F2[workflow_todo_for_role 次之]
    E --> F3[graph_frontier_for_role 再次之]

    F1 --> G[直接 navigate 到最佳 preserved target]
    F2 --> G
    F3 --> G

    G --> H[新角色下延續探索]
```

---

## 目前實作中的主要資料流

```mermaid
flowchart LR
    A[useful workflow outcome]
    B[workflow reflection]
    C[cross-role targets]
    D[role-blocked frontier]
    E[role score history]
    F[role switch]
    G[preserved target activation]

    A --> B
    B --> C
    C --> D
    D --> E
    E --> F
    F --> G
```

---

## 各模組在做什麼

## 1. `workflow reflection`

用途：

- 當某次互動真的帶來 coverage / state / URL 收益後
- 不只記錄「剛剛成功了」
- 還要推論「這次成功之後，接下來哪些 target 值得追」

它會把 target 分成：

- 當前角色可消化的 target
- 當前角色不可消化的 cross-role target

---

## 2. `role-blocked frontier`

用途：

- 保存「現在這個角色吃不到，但別的角色可能吃得到」的 URL
- 避免 agent 誤以為 frontier 已經空了

這也是現在 `DONE gate` 能拒絕太早結束的重要原因。

---

## 3. `role-value scoring`

用途：

- 不是看到 cross-role target 就立刻切
- 而是先算切換值不值得

目前主要看的訊號包括：

- cross-role followups 數量
- workflow todo 數量與型態
- role-blocked frontier 強度
- graph frontier hints
- stall 程度

所以它是「價值判斷器」，不是單純計時器。

---

## 4. `role-cycle guard`

用途：

- 避免系統太頻繁、太早、太不穩地切角色

目前主要 guard 有：

- `min_step`
- `min_elapsed_seconds`
- `min_stall_steps`
- `min_dwell_steps`
- `max_switches`

但如果 cross-role backlog 很強，會啟動：

- `backlog override`

也就是：

- 平常保守
- 真的有跨角色價值時可提早切

---

## 5. `preserved target activation`

用途：

- 避免切完角色後只停在 landing page 發呆
- 讓切換真的能立刻兌現成 coverage 行動

做法是：

1. 先把 preserved targets 回灌 frontier
2. 再直接 activate 最值得的一個 target

這是現在 role 機制比早期版本更重要的改進。

---

## `role-value` 和舊式 `stall-switch` 的差別

```mermaid
flowchart TD
    A[舊式 stall-switch] --> A1[卡住 N 步]
    A1 --> A2[直接切角色]

    B[現在的 role-value] --> B1[先探索並累積 cross-role backlog]
    B1 --> B2[保存 blocked frontier]
    B2 --> B3[計算切換分數]
    B3 --> B4[通過 guard 或 override]
    B4 --> B5[切換後立即吃 preserved target]
```

簡單說：

- 舊版比較像「因為卡，所以換」
- 新版比較像「因為別的角色真的有值，所以換」

---

## 目前最重要的限制

雖然這套機制已經比以前完整很多，但目前仍有幾個限制：

1. 主要完整套用在 `Gadael`
2. cross-role backlog 雖然能保存，但切換後的變現速度仍可能太慢
3. landing page normalization 仍然可能吃掉一部分切換後預算
4. 若前面 workflow reflection 沒有及早產生高品質 cross-role target，role 機制再好也只能晚切

所以 role 機制目前比較像：

- 一個已經成形的 generalized skeleton
- 但在不同 AUT 上的泛化還沒完全做滿

---

## 論文寫法建議

如果之後要把這套東西寫進 paper，我會建議用這個描述：

> We treat role switching not as a periodic fallback, but as a value-driven decision over preserved cross-role frontier. Useful workflow outcomes are reflected into role-scoped follow-up targets; targets inaccessible to the current role are preserved as blocked frontier, scored for switch value, and activated immediately after a successful role transition.

中文可以寫成：

> 我們將角色切換視為一種由價值驅動的 frontier 重配置，而不是單純的定期 fallback。當某次 workflow 成功後，系統會把後續 target 映射到對應角色；對於目前角色無法消化的 target，則保存為 blocked frontier，待其切換價值足夠時觸發角色轉換，並在切換後立即優先啟動。

---

## 相關參考

- [2026-06-22_GADAEL_GENERALIZED_BREAKOUT_EVAL.md](/home/maple/AgentOccam/aiguide_standalone/docs/experiments/2026-06-22/2026-06-22_GADAEL_GENERALIZED_BREAKOUT_EVAL.md)
- [2026-06-23_PAPER_RQ_AND_METHOD_EVOLUTION_ZH.md](/home/maple/AgentOccam/aiguide_standalone/docs/experiments/2026-06-23/2026-06-23_PAPER_RQ_AND_METHOD_EVOLUTION_ZH.md)
- [2026-06-23_SHORT_VALIDATION_ROLE_VALUE_FIXES.md](/home/maple/AgentOccam/aiguide_standalone/docs/experiments/2026-06-23/2026-06-23_SHORT_VALIDATION_ROLE_VALUE_FIXES.md)

---

## 補充：Frontier 機制圖解

前面的 role-value 圖，其實有一個隱含前提：

- frontier 不是單一 queue
- frontier 也不是用完就沒了

目前系統的 frontier 比較像一個「多來源、多層級、可回補」的候選路徑池。

---

## Frontier 主流程圖

```mermaid
flowchart TD
    A[新 URL / 新 target 產生] --> B{來源是什麼?}

    B -->|一般導覽 / read link| C[Tier 1 frontier]
    B -->|create / register / search 類| D[Tier 2 frontier]
    B -->|login / session 類| E[Tier 3 frontier]
    B -->|workflow reflection| F[workflow targets]
    B -->|role 吃不到| G[role-blocked frontier]
    B -->|workflow todo ledger| H[todo frontier]
    B -->|graph context / frontier hints| I[graph frontier]
    B -->|structured observer rebuild| J[observer frontier]

    F --> C
    H --> C
    I --> C
    J --> C

    C --> K[BFS dequeue]
    D --> K
    E --> K

    K --> L[實際 navigate / interact]
    L --> M{有沒有新收益?}

    M -->|有| N[產生新 state / 新 reflection / 新 frontier]
    M -->|沒有| O[demotion / cooldown / similarity throttle]

    O --> P{frontier 變空或低收益 plateau?}
    P -->|否| K
    P -->|是| Q[workflow cycle refresh]

    Q --> R[plateau workflow targets]
    Q --> S[self-bootstrap queue]
    Q --> T[runtime graph re-prime]
    Q --> U[structured observer rebuild]
    Q --> V[cold storage awaken]

    R --> C
    S --> C
    T --> C
    U --> C
    V --> C
```

---

## Frontier 層級圖

```mermaid
flowchart LR
    A[Tier 1]
    B[Tier 2]
    C[Tier 3]
    D[workflow todos]
    E[graph frontier]
    F[structured observer rebuild]
    G[role-blocked frontier]
    H[plateau workflow targets]

    D --> A
    E --> A
    F --> A
    H --> A

    G -.切到正確 role 後回灌.-> A
```

簡單說：

- `Tier 1` 是最主要的直接導覽 frontier
- `Tier 2` 偏 create / register / search
- `Tier 3` 偏 login / session 類
- 其他模組大多最後都會回灌到 `Tier 1`

所以 `Tier 1` 很像最終消費層。

---

## Frontier 來源圖

```mermaid
flowchart TD
    A[seed URLs] --> Z[frontier]
    B[live discovered links] --> Z
    C[workflow reflection] --> Z
    D[workflow todo ledger] --> Z
    E[graph frontier hints] --> Z
    F[plateau workflow target injection] --> Z
    G[structured observer rebuild] --> Z
    H[role switch preserved targets] --> Z
    I[cold storage awaken] --> Z
```

這張圖的重點是：

**frontier 不是只靠爬到的 link。**  
它還會吃：

- workflow 後續待辦
- graph 記憶中的高價值路徑
- plateau 時重打的 workflow target
- structured observer 從畫面重建的連結
- role switch 後喚醒的 preserved target

---

## Frontier 枯竭後的回補流程

```mermaid
flowchart TD
    A[BFS exhausted / frontier 幾乎空] --> B[workflow cycle refresh]
    B --> C{先打哪種補給?}

    C --> D[plateau workflow targets]
    C --> E[self-bootstrap queue]
    C --> F[runtime graph re-prime]

    F --> G{graph 有沒有成功注入?}
    G -->|有| H[回到 BFS]
    G -->|沒有| I[structured observer rebuild frontier]

    I --> J{observer 有沒有成功注入?}
    J -->|有| H
    J -->|沒有| K[awaken cold storage]

    K --> H
```

這個回補順序很重要，因為它表現出目前系統的偏好：

1. 先試著回到高價值 workflow
2. 再從 graph 記憶補一般候選
3. 如果 graph 也空了，再從畫面當場重建
4. 最後才喚醒冷藏過的舊路徑

---

## Frontier 與 role 的關係

`role-value` 其實可以看成一種 frontier 重配置器。

```mermaid
flowchart TD
    A[當前 frontier] --> B{目前 role 能不能消化?}
    B -->|能| C[留在本地 frontier]
    B -->|不能| D[保存為 role-blocked frontier]

    D --> E[role-value scoring]
    E --> F[role switch]
    F --> G[把 preserved frontier 回灌]
    G --> H[立即 activate 最佳 target]
```

所以 role 機制不是獨立於 frontier 的另一套系統。  
它本質上是在處理：

- **哪些 frontier 現在可吃**
- **哪些 frontier 先保存**
- **什麼時候切換條件成熟**
- **切換後怎麼把保存的 frontier 兌現**

---

## Frontier 各模組的白話解釋

## 1. `Tier 1 / Tier 2 / Tier 3`

這三層是最基本的 BFS queue 分層：

- `Tier 1`：一般導覽、read 類候選，最常被消耗
- `Tier 2`：create / register / search 類較高互動入口
- `Tier 3`：login / session 類候選，通常優先度最低

所以不是所有 link 一視同仁排同一條隊。

## 2. `workflow todo ledger`

用途：

- 把 workflow 成功後得到的可驗證 follow-up 保留下來
- 避免 agent 只記得「剛剛有成功」，卻忘了「接下來該去哪」

這是把短期成功轉成 durable frontier 的方法。

## 3. `graph frontier`

用途：

- 從 site map / graph memory 裡重新找回值得 revisit 的路徑
- 當 live DOM 沒有明顯新 link 時，仍然能回頭打舊圖上的高價值節點

## 4. `structured observer rebuild`

用途：

- 當 frontier 幾乎空了，但畫面其實還有很多可點元素
- 用結構化 observer 當場重建一小批候選 URL

這對 modal / shell / SPA 類介面特別重要。

## 5. `plateau workflow targets`

用途：

- 當 BFS 宣稱快吃完了，但 coverage stall 顯示其實只是陷入低收益區
- 系統會重新注入一批 workflow-like URL

這不是盲目重跑，而是有偏好地把：

- request
- calendar
- edit
- create
- invitation

這類 workflow 路徑再推回 frontier。

## 6. `role-blocked frontier`

用途：

- 現在這個角色吃不到的 target，不直接丟掉
- 等切到對的 role 再回灌

這是 `role-value` 會有意義的根本，否則換角色只是在空轉。

---

## 一句話總結 frontier

如果也要用一句話總結目前 frontier 設計，我會寫成：

> The frontier is not a single BFS queue, but a multi-source, role-aware, recoverable candidate pool that can be replenished from workflow memory, graph context, structured observation, and preserved blocked targets.

中文可以寫成：

> 目前系統的 frontier 不是單一 BFS 佇列，而是一個可由 workflow 記憶、graph context、structured observation 與 blocked target preservation 持續回補的多來源、角色感知式候選池。
