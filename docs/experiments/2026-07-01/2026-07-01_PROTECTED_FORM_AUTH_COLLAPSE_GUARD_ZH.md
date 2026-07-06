# 2026-07-01 Protected-Form Auth Collapse Guard

## 問題背景

Gadael 最新一輪 `online-attention` run 顯示：

1. agent 進入原本有 coverage 價值的 business form；
2. session 在中途掉掉；
3. 前端殼仍停在原本 route，例如 `/account/requests/absence-edit`；
4. DOM 上出現 `username/password` 與 `Sign In` 類訊號；
5. browser runtime 同時出現 `401` 或 `/rest/anonymous/formlogin` 失敗；
6. 但系統把它當成 `GENERIC_FORM` 或 `stuck form`，持續重填重送。

這會造成兩個壞結果：

- coverage 停在同一段；
- 記憶體持續成長，最後被 `memory_guard` 終止。

## 這次修正的設計原則

這一刀**不是**針對 `absence-edit` 的單一路徑修補。  
採用的是一個泛用判定：

> 當一個原本應屬於 protected business route 的表單，同時出現 login-shell 訊號與 auth failure 訊號時，應視為 `auth-collapse disguised as workflow form`。

## 泛用判定條件

系統會在下列條件同時成立時啟動 guard：

1. route scope 屬於 `admin` 或 `account`
2. 不是明確 `/login` 或 `/register` route
3. 表單中同時出現 `ACCOUNT/EMAIL/USERNAME` 與 `PASSWORD`
4. 頁面文字或欄位線索含有 `Sign In / Login / Forgot password` 類訊號
5. browser runtime 近期有 auth-related issue，例如：
   - `/rest/admin/...` 401
   - `/rest/account/...` 401
   - `/rest/user` 401
   - `/rest/anonymous/formlogin` 400/401
6. 且目前已知處在 authenticated context，或該 state 已開始重訪 / stall

## 實際控制效果

### 1. 阻止 false login normalization

若偵測到這是 protected-form auth collapse，則：

- 不再把 `LOGIN_FORM` 降成 `GENERIC_FORM`

### 2. 把被誤判的 generic form 拉回 login form

若前面分類或 live DOM enrichment 讓頁面已經變成 `GENERIC_FORM`，則：

- 會再被拉回 `LOGIN_FORM`

讓控制流重新走既有的 re-auth / tier-defer / vault-login 分支。

### 3. 阻止 stuck-form recovery 誤接球

若此時頁面其實是 auth collapse：

- `_should_force_stuck_form_submit(...)` 直接返回 `False`
- `_stuck_form_submit_exhausted(...)` 也不再成立

換句話說，不再讓 `StuckForm` 在假業務表單上重試。

## 為什麼這算泛用

這不是在修某個 AUT 的某個 route，而是在修一種常見失敗型態：

- protected workflow page
- session / auth collapse
- login shell 疊回原 route
- agent 誤以為仍在正常 workflow form

這個型態在其他需要登入、角色切換、權限 API 的 AUT 上同樣可能發生。

## 小範圍驗證

本次新增的 focused tests 包含：

1. auth collapse 存在時，不做 false-login normalization
2. auth collapse generic form 可被拉回 `LOGIN_FORM`
3. auth collapse 狀態下，`StuckForm` 不再觸發

目的不是宣稱 coverage 已提升，而是先確認：

- 控制流不再走錯分支
- 記憶體不再被 stuck-form loop 放大

## 下一步觀察重點

你下一輪手跑時，建議看：

1. `run_python.log`
   - 還有沒有 `FalseLoginForm -> GENERIC_FORM` 後馬上 `StuckForm`
2. `agent_status.json`
   - `browser_runtime.recent`
   - `stage`
3. `memory_samples.log`
   - 是否還會在 coverage 停住時一路往上長

如果這一刀有效，Gadael 下一輪應該更傾向：

- 進入 re-auth / recovery
- 或離開這個 protected route

而不是留在同一個假表單上反覆送出。
