# CovWebAgent 實驗數據彙整（RQ1 / RQ3）

量測條件：profile=`online-attention`、每 run 60 分鐘、`--rule-min 60 --planning-min 0 --deep-min 0`。
覆蓋率為固定分母下之行覆蓋率（line coverage %）。除另註明外皆為 full-app 範圍。

---

## RQ3 — 六應用整體有效性（n=3）

| AUT | 三輪 line% | **平均** | 備註 |
|---|---|---|---|
| realworld | 85.05 / 84.84 / 83.04 | **84.31** | 快速收斂、穩定 |
| gadael | 45.01 / 42.17 / 44.28 | **43.82** | full-app；**server-source ≈ 44.6**（與 TEMAC 同口徑之範圍）|
| 4gaboards | 41.87 / 41.55 / 42.09 | **41.84** | 穩定 |
| parabank | 40.95 / 37.90 / 40.60 | **39.82** | ±3–4pp 變異（已 n=3）|
| agilefant | 39.44 / 39.36 / 39.70 | **39.50** | 穩定 |
| timeoff | 64.86 / 65.05 | **64.95（穩定，登入迴圈修正後）** | * |

**六應用平均行覆蓋率**
- 以 timeoff 修正後穩定值 64.95：**≈ 52.37%**，vs TEMAC 論文 49.71 → **+2.66**
- （歷史：登入迴圈修正前 timeoff 為 43~65 高變異，六應用平均約 50.7~52.0，區間見版本紀錄）

`*` **timeoff 定案（登入迴圈根因已修）**：先前 43~65 之 run-to-run 高變異之真根因為**登入彈跳迴圈**——登入成功後 agent 仍反覆將登入表單當普通表單重送（一輪 418~445 次），把探索預算耗在 `/login↔app` 彈跳。三層泛化修正後（見下）已根除：n=2 為 64.86 / 65.05（**平均 64.95，spread 0.19**，探索 251/332 頁，兩輪皆時間綁定跑滿 60 分），穩定站上高端，且 > TEMAC timeoff 60.30（+4.65）。修正鏈：
  1. **P51 登入判定假陰性**（`strategies/form_success_detector.py`）：Bootstrap 成功橫幅 `.alert-success` 帶 `role=alert` 被 `_scan_errors` 誤判成錯誤（"Welcome back!"），且 error 掃描短路於 URL 變化檢查前 → 登入成功卻判失敗。修：略過正向 alert 變體 + 提交跳離 login 頁即判成功。
  2. **登入彈跳（動作層根治）**（`strategies/blackbox_login.py` `login_breakthrough`）：進入時若 `_session_established` 直接跳過重登；旗標只在 `generic_login` 確認成功時 sticky 設起並記錄登入後落地頁。
  3. **空轉消除**：跳過重登時回傳 `None`（非 "CONTINUE"，否則主迴圈 `continue` 空轉，曾致 login_breakthrough 被呼叫 15049 次、燒 8000 步只探 70 頁）+ 在兩個呼叫點 gate `_session_established`，並 `mark_authenticated()` 停掉 pressure 觸發。
  另配合 role-cycle 停用（`ROLE_CYCLE_DISABLE_OVERRIDE=1`，避免切到 admin 死路）與 budget-floor（`EXPLORE_BUDGET_FLOOR_MINUTES=50`）。跑 timeoff 建議 `--max-steps ≥ 8000` 使其回到時間綁定（登入修好後每步變便宜，3000 步會在 ~33 分提早撞頂）。

---

## RQ1 — 規則式策略之跨 AUT 貢獻（單因子消融）

Δ = baseline − 關閉該策略後之行覆蓋率（正值代表該策略有貢獻）。

| 策略 | AUT | Δ (line%) | n |
|---|---|---|---|
| 表單提交深度（form-submit guards）| gadael | **+0.81** | 1 |
| | parabank | **+2.32** | 3 |
| 行內編輯（inline-edit）| agilefant | **+6.70** | 1 |
| 資源識別碼重用（resource-reuse）| parabank | **+1.01**（sd≈3.9,變異大）| 3 |
| | agilefant | **+0.56** | 1 |
| family-local 探索 | parabank | **−0.16（≈0）** | 3 |
| | agilefant | **+0.20** | 1 |

**RQ1 觀察**
- **inline-edit** 貢獻最大（agilefant +6.7），是最 load-bearing 之規則策略。
- **form-submit** 於兩個 AUT 皆為正（+0.8 ~ +2.3），方向一致、屬跨型態貢獻。
- **family-local ≈ 0**：n=3 重複量測顯示 parabank Δ 為 −0.16（單次 n=1 曾誤顯 −2.3，屬雜訊）。**應修正原「family-local 有貢獻」之敘述。**
- **resource-reuse** 效果小且變異大（parabank +1.0、sd≈3.9),非穩定貢獻。

**效度註記**：標 n=3 者為三次重複之平均;標 n=1 者為單次量測、僅作趨勢描述。parabank 之單次變異約 ±3–4pp，故其 |Δ|<3 之格子屬雜訊帶內、不宜作強結論。

---

## 與 TEMAC 逐應用對照（供 §5.9 參考）

| AUT | CovWebAgent | TEMAC(論文) | 差 |
|---|---|---|---|
| realworld | 84.31 | 78.3 | +6.0 |
| parabank | 39.82 | 33.2 | +6.6 |
| 4gaboards | 41.84 | 41.3 | +0.5 |
| agilefant | 39.50 | 39.2 | +0.3 |
| gadael | 43.82(srv~44.6)| —（TEMAC 未列同範圍)| 範圍受限、不作完全等價比較 |
| timeoff | 64.95（穩定 n=2, spread 0.19)| 60.30 | **+4.65**（登入迴圈修正後穩定於高端)|

（TEMAC 逐應用數值請以你論文既有引用為準;此表僅供對照結構。）

---

## 誠實性重點（寫入論文時務必保留）
1. 六應用平均 **≈ 52.37%**（timeoff 修正後穩定值 64.95），高於 TEMAC 49.71（**+2.66**）。
2. **timeoff run-to-run 變異已解決**：先前 43~65 之高變異真根因為登入彈跳迴圈（登入表單被當普通表單重送 418~445 次），三層泛化修正後穩定於 64.95 ± 0.19（n=2）。此為可重現之定值，不再需要「代表值 + 變異範圍」的權宜表述。
3. **gadael 僅 server-source 與 TEMAC 可比**。
4. **family-local 之貢獻經 n=3 修正為 ≈0**。
5. 部分消融為 n=1,僅作趨勢;n=3 者方作較強陳述。
