# 2026-07-01 Gadael 早夭真因修正：memory_guard cooldown 誤殺 + Chromium 記憶體成長

## 為什麼要再修一次

先前一輪把焦點放在 auth collapse（memory_guard rebuild 洗掉 cookie 造成大範圍 401），並加了 storage_state 保留。但那之後 Gadael 仍然沒改善，最新一輪（`20260701_2323`，含 storage_state 修正）反而**只跑到 step 6（5 分鐘）就被 memory_guard 終止**，coverage 40.7/22.3。

重新看 run log + `memory_samples.log`，確認真正的 blocker 不是 auth collapse，而是**記憶體天花板**：

### 事實 1：Python 端記憶體是有界的

`sequential_20260701_223132`（16 分鐘那輪）的逐點取樣顯示：

- Python 主行程 RSS 在 **600–900MB 之間上下震盪**，GC / trim 有在運作，沒有失控。
- Chromium 每次 rebuild 換一個新 PID，從 ~200MB 爬到 ~620MB（主行程），再加上它 spawn 出來的 renderer / GPU / utility 子行程，整棵 tree 才是 guard 看到的 ~2200MB 大宗。

### 事實 2：Chromium 每步成長 + rebuild 後 reload 整個 SPA

從 guard 自己記的 tree RSS 軌跡（每次 rebuild 後重複同一模式）：

```
rebuild → ~1256MB → 下一步 ~1999MB → ~2061 → ~2169 → ~2303 → rebuild → ~1297 → ...
```

- rebuild 後第一步就 **+700MB**（重新載入整個 Gadael AngularJS app）。
- 之後每個 hash-route 導覽再 **+~130MB**（`#/account/...`↔`#/admin/...` 只是 hash 變化，`page.goto` 不會 full reload，Angular 的 JS heap 不會被釋放）。

### 事實 3：真正殺掉 run 的是 cooldown 邏輯，不是記憶體用盡

`_maybe_enforce_memory_guard`（`main.py`）原本的判斷：

```python
can_rebuild = (not hard_limit_hit and rebuilds < max_rebuilds
               and step - last_rebuild_step >= rebuild_cooldown_steps)
if can_rebuild: ... rebuild ...
# 否則一律 terminate
```

`MEMORY_GUARD_REBUILD_COOLDOWN_STEPS=4`。所以：

- `20260701_2323`：step 4 rebuild，step 6 RSS 又回到 2210MB（**cooldown 內**，6-4=2<4），且**遠低於 hard limit 2600**，卻因為 `can_rebuild=False` 直接 **terminate**。
- `20260701_2231`（16 分鐘那輪）只是運氣好，cooldown 那幾步剛好沒破 2200，撐比較久。

換句話說：cooldown 本來只是要「避免 rebuild 抖動」，卻被誤用成「cooldown 內只要破 soft limit 就直接殺 run」。這才是 step 6 早夭的直接原因。

## 這次的兩刀（使用者選定方向，刻意不動 limit 以維持 benchmark 可比性）

### 刀 1：cooldown 內不該誤殺（`main.py::_maybe_enforce_memory_guard`）

把 can_rebuild 拆成可辨識的原因，並新增一個 deferral 分支：

- 若「破 soft limit、但 **還在 rebuild cooldown 內**、rebuild 額度還有、且 **低於 hard limit**」→ 回傳新的 `"throttled"` 狀態，**不 terminate**。
- 我們在這之前已經做過 soft throttling + heap reclaim，讓 run 繼續往前做事，等 cooldown 一過就能正常 rebuild。
- **hard limit 仍然是真正的安全網**：cooldown 內若真的一路衝破 2600，照樣 terminate。
- rebuild 額度真的用盡（且沒有 productive refund 補回）→ 仍然 terminate（維持原行為）。

caller（`main.py:25526` 一帶）本來就只對 `"recovered"`/`"terminate"` 特判，其餘值等同「繼續正常這一步」，所以 `"throttled"` 自然被當成 continue。

### 刀 2：降低 Chromium 記憶體成長（`infrastructure/browser_drivers.py`）

`PlaywrightDriver.start()` 新增保守、對 headless DOM 爬取行為中性的 launch flags（新方法 `_low_memory_chromium_args()`，由 `BROWSER_LOW_MEMORY` 控制，預設開）：

- `--disable-gpu` / `--disable-software-rasterizer`：省掉獨立 GPU 行程（headless 不需要）
- `--disk-cache-size=0` / `--media-cache-size=0`：不留快取
- `--disable-dev-shm-usage`、`--disable-background-networking`、`--disable-extensions`、`--disable-back-forward-cache`
- `--js-flags=--max-old-space-size=512`（`BROWSER_V8_MAX_OLD_SPACE_MB` 可調，設 0 則省略）：**直接對 renderer 的 V8 old space 設上限**，壓住每步 hash-nav 造成的 heap 成長。

這是泛用的（不是 Gadael hardcode），對其他 SPA 型 AUT 同樣有幫助。

## 驗證

- `python -m py_compile main.py infrastructure/browser_drivers.py`（含測試檔）通過。
- `pytest tests/test_browser_error_recovery.py`：42 passed（含新測 `test_memory_guard_defers_instead_of_terminating_during_rebuild_cooldown`、`test_memory_guard_still_terminates_in_cooldown_when_rebuilds_exhausted`）。
  - 順帶修掉這個 WIP 測試檔一個 pre-existing 的 cross-test 汙染：`TestMemoryGuard._make_ctx` 缺 `enable_action_failure_memory` / `_action_failure_count`，full-file 跑會偶發 `AttributeError`（未修前 full-file 24 failed，修後 42 passed）。
- `pytest tests/test_browser_driver_navigation.py`：新增 `TestPlaywrightDriverLowMemoryArgs` 4 個測試（預設開、可關、V8 上限可調/可省、start() 真的把 args 傳進 launch）。
- `pytest tests/test_p40_p41_p42.py`、`tests/test_gadael_role_workflow_targets.py`：全通過。
- **實機 smoke**：真的用這組 flags 啟動 headless Chromium → 導覽 OK → storage_state snapshot 經過一次 close/rebuild 能還原 → 沒有 flag 打錯導致 crash。

## 下一輪手跑要看的點

1. `run_python.log`
   - 是否還在 rebuild 後 2 步就 `Stopping run ... memory_guard`；預期改成看到 `Deferring rebuild ... throttling instead of terminating`。
   - 每步 tree RSS 成長是否從 ~130MB/step 降下來（V8 cap 生效）。
2. run 是否能撐過原本 9–17 分鐘的早夭點，真正用到 60 分鐘預算。
3. coverage 能否從 40–43% / 22–24% 往上推。

## 觀測結果（cooldown-deferral 生效後）

- `20260701_2351`：**45.1% line / 26.9% branch，17 分鐘**，明顯跳出 40–43% plateau。log 可見 `Deferring rebuild ... throttling instead of terminating`。
- 但仍在 **step 28（~10 分鐘）** 因為把 4 個 rebuild 全部用完而終止（`rebuild 1/4→2/4→3/4→4/4 → Stopping`），只用了 60 分鐘預算的 ~1/6。
- 造訪路徑仍只有 7 個 family（account/calendar、account/requests、absence-edit、admin/requests、admin/user-edit、admin/users、home）。admin 的 rights / rightrule / rightrenewal / departments / collections / invitation 這些「剩下 ~53% coverage 所在」完全沒碰到 —— 因為 run 太早死，還沒輪到深入 admin 設定頁。

結論：往 47%+ 的**主要槓桿是「活得夠久、用滿 budget」**，breadth 會隨時間自然展開。

## 為此追加的設定（皆不動 RSS 天花板，維持可比性）

`parallel_env.py` gadael 區塊：

- `MEMORY_GUARD_MAX_REBUILDS` 4 → **8**：rebuild 只是重置 browser heap、不改 limit，所以多給幾次等於多買 runtime，讓 coverage 短暫 plateau（refund 暫停）時不會馬上死。
- 明確接上 `BROWSER_LOW_MEMORY=1` / `BROWSER_V8_MAX_OLD_SPACE_MB=512`（對應 `_low_memory_chromium_args`）。

下一輪預期：per-step RSS 成長變小 + rebuild 額度變多 → run 撐到 30–60 分鐘 → 有機會把 45% 往 47%+ 推。

## 追加分析（2026-07-02）：memory 修好之後，天花板變成 breadth

`20260702_0417`：**45.5% / 27.2%，23 分鐘 / 45 步**（`MAX_REBUILDS=8` + cooldown-deferral 生效，撐比之前久）。但 coverage 幾乎沒動（45.1→45.5%），因為多出來的時間都花在**點過一個又一個 `/admin/users/:token` 使用者詳情頁**（同一 template，幾乎 0 新 coverage）。

關鍵證據（`structured_observer_history.jsonl` 全程掃描）：agent **早就看到** admin config 區塊的連結——
`/admin/rights`（Edit leave right）、`/admin/department-edit`（New department）、`/admin/invitation-edit`（Send invitations）、`/admin/beneficiaries/:id`、`/admin/departments/:id`、以及每個使用者的 `account-rights` / `account-collections` / `account-schedulecalendars`——但 frontier 一直選「看下一個使用者」而不是進這些 family。

排除掉的假設：
- **不是** privilege 問題：auth bootstrap 用 `/rest/anonymous/createfirstadmin` = 完整 super admin。
- **不是** id-family 爆炸：`/admin/users/<24 hex>` 會被 `_canonicalize_path_segment` 正規化成 `:token`，collapse 成單一 family。
- **不是** visibility：連結確實有被 structured observer 擷取到。

所以剩下 ~53% 未覆蓋（rights / collections / types / renewals / calendars / beneficiaries / departments 管理）純粹是**探索策略沒把 frontier 推進那些 family**。

## Breadth 修正：未訪 family novelty boost（泛用、不引外部 sitemap）

新增 `_frontier_url_rank` 的一個加分項 `_frontier_unvisited_family_novelty_boost`（`main.py`）：

- 對「`_similarity_route_family_key` 從未被 visit（`_family_local_stats[family].visits==0`）」的 frontier 候選給 **+3.0** boost；
- 若該 route path 命中 config/editing 語意（`new/create/edit/settings/admin/manage/invite/...`）再 **+1.5**（config 頁通常藏最多未測程式碼）；
- 明確排除：非 app route / root、`logout|forgot|reset-password|error|denied`、以及已被 family-local 抑制/隔離的 family。

排序關係：**live workflow work（unfinished_score → 約 +8）> 未訪 family（+3～4.5）> 重訪已飽和 template（0）**。只用 agent 自己發現的連結，不塞外部地圖，維持 benchmark 可比性；且對所有 AUT 預設開（`ENABLE_FRONTIER_UNVISITED_FAMILY_BOOST=1`，`FRONTIER_UNVISITED_FAMILY_BOOST` / `..._CONFIG_BONUS` 可調）。

驗證：新增 `tests/test_frontier_priority.py::UnvisitedFamilyNoveltyBoostTests`（4 測，涵蓋飽和 family 不加分、config family +4.5、config 勝過 leaf、deny/suppress/disable），加上既有回歸共 171 passed。

下一輪預期：agent 在 admin scope 不再空轉點使用者，而是進 `/admin/rights`、`/admin/collections`、`/admin/department-edit`、`/admin/invitation-edit`、以及 per-user 的 account-rights/collections/calendars → coverage 有機會往 47%+ 推。

## 尚未處理（若下一輪還是不夠）

- 若 Chromium heap 仍成長太快，可再加「每 N 步強制 full reload（非 hash-nav）」重置 Angular JS heap，或進一步縮 `BROWSER_V8_MAX_OLD_SPACE_MB`。
- storage_state 保留（前一刀）與本刀正交，兩者並存：rebuild 後既保留登入、也不再因 cooldown 誤殺。
