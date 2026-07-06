# 2026-06-30 Benchmark Regression Audit and Timeoff Route Guard

## 結論

最新六 AUT 結果中，只有 `Realworld` 與 `4gaBoards` 已達目標。`Timeoff` 的
`58.08%` 是真實退步，但沒有證據顯示是 memory-pressure throttling 造成；該
機制在非 Gadael AUT 沒有觸發。主要失效是：

1. `repeated_error_message` 將 `/users/edit/:id` 的錯誤擴大成 `/users` 父層
   blacklist，連 schedule、absences、add 等高價值 sibling 都被壓制。
2. productive activation 仍可能選中已處於 actionability cooldown 或 workflow
   demotion 的 calendar route，造成 queue skip 與重新導航循環。

本次修正將重複錯誤限制在完整 canonical route variant，並讓低證據的
productive/sitemap 候選尊重現有 navigation guard。

## 最新結果

| AUT | 目標 line | 最新 line | branch | 差距 | 判讀 |
| --- | ---: | ---: | ---: | ---: | --- |
| Realworld | 80.21 | 85.26 | 73.03 | +5.05 | 達標 |
| 4gaBoards | 38.53 | 39.38 | 33.56 | +0.85 | 達標 |
| Timeoff | 60.30 | 58.08 | 44.79 | -2.22 | 退步 |
| Gadael | 47.53 | 42.16 | 23.44 | -5.37 | memory guard 中止 |
| Parabank | 33.00 | 24.37 | 61.63 | -8.63 | prerequisite workflow 未完全展開 |
| Agilefant | 38.67 | 31.07 | 63.28 | -7.60 | 有進步但 productive chain 仍不夠深 |

代表 artifact：

- `results/20260630/realworld/20260630_0758_realworld_role-value`
- `results/20260630/4gaboards/20260630_0658_4gaboards_role-value`
- `results/20260630/timeoff/20260630_1520_timeoff_role-value`
- `results/20260630/gadael/20260630_1620_gadael_role-value_12m_42.2-23.4`
- `results/20260630/parabank/20260630_1632_parabank_role-value`
- `results/20260630/agilefant/20260630_1733_agilefant_role-value`

## Timeoff Regression Evidence

退步 run 在 60 分鐘內執行約 1498 steps，但只有 26 個左右 unique URLs，明顯
是低收益重播而不是步數不足。後段 log 可見：

- `/users/edit/1` 的錯誤把 `/users/edit/:id`、`/users/edit`、`/users` 一起
  blacklist。
- `/calendar/teamview?department=1` 的相同 state 被重訪超過 100 次。
- calendar route 一方面被 actionability cooldown / workflow demotion 阻擋，
  一方面又被 productive activation 重新加入。

因此本次不調整 Timeoff 的 memory policy，而修正 route suppression precision。

## 實作

### 1. Route-variant blacklist

新增獨立的 `route_variant:` key。重複 error/success/sticky message 達門檻時：

- blacklist exact page；
- blacklist 完整 canonical route shape；
- 不再自動擴大到所有 parent families。

例如 `/users/edit/1` 失敗後，`/users/edit/1/schedule` 與
`/users/edit/1/absences` 仍可探索。

warning banner 原本的 page-first、多 sibling 才升級 family 的行為保持不變。

### 2. Navigation-guard-aware activation

plateau/productive target ranking 現在會檢查：

- workflow demotion
- actionability cooldown
- similarity cooldown

一般 sitemap 或 coarse productive candidate 遇到 guard 時會被拒絕；只有具有
高分 materialized workflow evidence 的 target 可以保留。

## 測試

- `tests/test_bfs_temac.py`: `257 passed, 5 subtests passed`
- `tests/test_p38_optimizations.py`: `57 passed`

新增測試覆蓋：

1. edit route 發生 repeated error 時，不會封鎖 schedule sibling。
2. productive activation 不會選擇處於 actionability cooldown 的低證據 sitemap
   route。

## Timeoff 5+5 Smoke

Artifact：

`results/20260630/timeoff/20260630_2054_timeoff_role-value`

結果：

| 指標 | 數值 |
| --- | ---: |
| 時間 | 9m50s |
| Line | 51.85% |
| Branch | 39.58% |
| Steps | 118 |
| Pages | 20 |
| Raw states | 35 |
| Termination | `shutdown_requested` |
| Timeoff container memory near finish | 約 111 MiB |

行為證據：

- `/users/edit/1/schedule`、`/users/edit/3/schedule`、`users/add`、
  `users/import`、`requests` 都被實際觀測。
- `calendar/teamview` 約 9 次觀測，沒有重現前次後段 100 至 200 次的空轉。
- 最後候選仍同時保留 edit、schedule、absences 等 route variants。

這個 smoke 支持「退步控制問題已被修正」，但 10 分鐘結果不能證明 Timeoff 已
重新達到 `60.30%`。下一個正式驗證仍應是單 AUT 的 30+30 run。

## 其他 AUT 判讀

- `Realworld`：目前可作 regression guard，不需優先修改。
- `4gaBoards`：已高於目標，但安全邊界只有 `0.85`，正式結論仍需重複 run。
- `Gadael`：目前主要問題仍是 process-tree memory growth；42% 左右能探索，
  但尚未在 2200 MB guard 內完成 1 小時。
- `Parabank`：branch 已高，表示條件邏輯能觸達；line 低仍指向 prerequisite
  object 建立與 blocked follow-up 回補不足。
- `Agilefant`：31.07% 已高於舊的 26.85%，但 materialized target 的 local
  follow-up 深度仍不足，尚未轉成 38.67% line。

## 下一步

1. 單獨重跑 Timeoff 30+30，驗證是否回到 `60.30%` 以上。
2. Gadael 繼續以 bounded memory retention 改善，而不是降低探索功能。
3. Parabank 驗證 prerequisite retry ledger 是否能把高 branch 轉成 line。
4. Agilefant 延長高價值 materialized chain 的局部 follow-up window。

