# Gadael Login-Wall Replay Filter Validation

日期：2026-06-30  
AUT：`gadael`  
設定：`role-value`  
驗證型式：單 AUT sequential smoke（`5 + 5` 分鐘）

---

## 1. 問題背景

最新 Gadael run 顯示，後段停滯不只是單純 coverage plateau，而是：

1. `memory_guard` 觸發後會重建 browser session。
2. post-recovery activation 會立即重打最近的 productive shortlist / plateau target。
3. 若這些 target 剛好已經退化成 `LOGIN_FORM` 牆，系統就會在同一批 route/family 之間反覆 replay。
4. replay 會把記憶體壓力與低收益循環一起放大，最後又被 `memory_guard` 收掉。

因此這一刀的目標不是直接提高最終 coverage，而是先修正：

- recovery 後不要立刻回撞剛證明是 login wall 的 route/family
- productive login-wall handoff 後，舊 family 要有更強的短期抑制

---

## 2. 本次修改

### 2.1 新增 recent login-wall block memory

在 [main.py](/home/maple/AgentOccam/aiguide_standalone/main.py) 中新增：

- `_recent_login_wall_routes`
- `_recent_login_wall_families`
- `_recent_login_wall_route_ttl_steps`
- `_recent_login_wall_family_ttl_steps`
- `_productive_login_wall_family_suppress_steps`

並新增 helper：

- `_remember_recent_login_wall_block(...)`
- `_get_recent_login_wall_block(...)`
- `_is_recent_login_wall_blocked(...)`

用途是把「剛被證明是 login wall 的 route/family」標記成短期不可重打。

### 2.2 recovery target 選擇時避開 recent login-wall block

以下 recovery 選擇器現在都會跳過最近被標記的 login-wall route/family：

- `_best_post_recovery_productive_target(...)`
- `_best_post_recovery_family_handoff_target(...)`
- `_best_productive_login_wall_handoff_target(...)`

另外 `_maybe_activate_post_recovery_target(...)` 在使用 plateau fallback target 時，也會過濾掉已被 block 的候選。

### 2.3 productive login-wall handoff 後加強舊 family 抑制

`_maybe_handoff_productive_login_wall(...)` 現在會：

1. 永遠記住當前 login-wall route
2. 若 handoff 目標換到不同 family，則把舊 family 一起記成 recent login-wall block
3. 同時加上較強的 family-local suppression，避免 2 到 3 步內立刻彈回去

---

## 3. 單元測試

已補上並通過：

- [tests/test_browser_error_recovery.py](/home/maple/AgentOccam/aiguide_standalone/tests/test_browser_error_recovery.py)
- [tests/test_gadael_role_workflow_targets.py](/home/maple/AgentOccam/aiguide_standalone/tests/test_gadael_role_workflow_targets.py)

重點驗證：

1. shortlist target 若剛被記成 login wall，post-recovery activation 會改選別的 target
2. plateau target 若第一個候選剛被 block，不會硬撞，會跳到下一個安全候選
3. productive login-wall handoff 後，舊 family 會進入 suppression

測試結果：

- `PYTHONPATH=/home/maple/AgentOccam/aiguide_standalone pytest -q tests/test_browser_error_recovery.py`
  - `36 passed`
- `PYTHONPATH=/home/maple/AgentOccam pytest -q tests/test_gadael_role_workflow_targets.py`
  - `45 passed`

---

## 4. Smoke 驗證

執行：

```bash
bash -lc "cd /home/maple/AgentOccam/aiguide_standalone && source /home/maple/AgentOccam/key.sh && /home/maple/AgentOccam/.venv/bin/python parallel_launcher.py --launch-mode sequential --profile role-value --rule-min 5 --planning-min 5 --deep-min 0 --max-steps 1200 --refresh-sec 30 --group-id smoke_gadael_family_handoff_20260630 gadael"
```

artifact：

- [results/20260630/gadael/20260630_0924_gadael_role-value_8m_40.0-21.7](/home/maple/AgentOccam/aiguide_standalone/results/20260630/gadael/20260630_0924_gadael_role-value_8m_40.0-21.7)

### 4.1 最終結果

- line coverage: `40.03%`
- branch coverage: `21.68%`
- termination: `memory_guard`

### 4.2 coverage 時序

| 時間 | line | branch |
| --- | ---: | ---: |
| 0m21s | 36.71 | 19.21 |
| 1m40s | 39.45 | 21.10 |
| 4m09s | 39.91 | 21.59 |
| 4m56s | 39.92 | 21.59 |
| 7m54s | 39.98 | 21.66 |
| 8m28s | 40.03 | 21.68 |

### 4.3 關鍵觀察

1. 這次 run 沒有在 1 分鐘附近就死掉。
2. `Productive Login-Wall Handoff` 在 live run 中再次出現。
3. handoff 之後，agent 並沒有立刻彈回原本那個 login-wall family 來回撞。
4. run 仍然會在後段被 `memory_guard` 收尾，但死法已從「快速 replay same wall」轉為「較慢的 workflow plateau + memory_guard stop」。

---

## 5. 本次結論

### 已被支持

可以保守宣稱，本次修改確實改善了：

- post-recovery replay hygiene
- productive login-wall handoff 後的短期回頭問題
- Gadael 在短跑下的穩定性

### 尚未解決

仍不能宣稱：

- Gadael 已恢復到歷史高點
- `memory_guard` 問題已完全解決
- 最終 coverage 已被這次修改明顯拉高

因為 smoke 最後仍停在約 `40%`，與目標 `47.53%` 尚有明顯距離。

---

## 6. 下一步建議

下一輪 1 小時 `role-value` 正式驗證時，優先觀察：

1. `Productive Login-Wall Handoff` 之後是否還會在 2 到 4 步內回撞同 family
2. `memory_guard` 之後的 target 是否改打別的 family，而不是同一條舊路
3. coverage 是否能突破 `40%` 平台，而不是只是更穩地停在 `40%`

若正式 run 仍停在 `40%` 左右，下一刀應從「plateau 後的 productive workflow re-entry」下手，而不是再繼續加重 login-wall suppression。
