# 本週實驗彙報 — 2026-06-15 至 2026-06-16

## 摘要

本週重點在於：修正 4gaboards 的啟動與格式適配問題、釐清序列化（sequential）運行中「提早完成 / 迴圈重複」兩類失敗模式、以及推進一套以「結果為導向」的 downweighting 設計以抑制低產出重試。Gadael 的早停問題經過消融測試已獲顯著改善（近期已回升至約 40% line coverage）；TimeOff 仍維持穩定。

## 本週重點（精華）

- 4gaboards：啟動與格式適配修正（2026-06-16）
  - 變更摘要：重用已啟動 AUT、簡化預登入流程、將 browser driver 鎖改為 `RLock()`、以及加強 `InputStrategyManager` 的格式感知值生成（email/tel/date/url/number 等）。
  - 驗證：短跑 smoke 驗證在約 2 分鐘內達到 `31.26%` line coverage，已經跨過「正常 ≥ 30%」門檻。
  - 詳細筆記：[2026-06-16 4gaboards Startup and Format Adaptation Fix](aiguide_standalone/docs/experiments/2026-06-16/2026-06-16_4GABOARDS_STARTUP_AND_FORMAT_ADAPTATION_FIX.md)

- 序列化（Sequential）卡住行為分析（2026-06-15）
  - 發現兩種不同失敗模式：1) 提早報告 DONE（tiny-graph false-DONE）；2) 在 workflow 機會中持續循環但未產出（workflow loops）。
  - 建議修復順序：先修 4gaboards 的 tiny-graph false-DONE gate，再對 workflow loop 加上 outcome-based penalty。
  - 詳細筆記：[2026-06-15 Sequential Stuck Result Analysis](aiguide_standalone/docs/experiments/2026-06-15/2026-06-15_SEQUENTIAL_STUCK_RESULT_ANALYSIS.md)

- 通用 downweighting 設計（2026-06-12）
  - 定義一套共享的 score 模型（priority = potential - repetition_cost - no_outcome_cost + breakout_bonus），並列出 element/page/cluster/family 四層降權策略與保護機制。
  - 詳細筆記：[2026-06-12 Generalized Downweighting Design](aiguide_standalone/docs/experiments/2026-06-12/2026-06-12_GENERALIZED_DOWNWEIGHTING_DESIGN.md)

- Coverage comparability 與可比性升級（2026-06-09）
  - 將 browser-side (Istanbul) 與 server-side 覆蓋率合併為基線，讓 `realworld`、`4gaboards`、`gadael` 等可被標註為 `comparable`。
  - 詳細筆記：[2026-06-09 Coverage Comparability Upgrade](aiguide_standalone/docs/experiments/2026-06-09/2026-06-09_COVERAGE_COMPARABILITY_UPGRADE.md)

- Gadael / TimeOff 穩定化（2026-06-10）
  - 主要修正：native `<select>` 的值強制對應、調整 role-value 預設以避免過度切換與早停；本地測試 `pytest` 通過（28 passed）。
  - 詳細筆記：[2026-06-10 Gadael / TimeOff Stabilization](aiguide_standalone/docs/experiments/2026-06-10/2026-06-10_GADAEL_TIMEOFF_STABILIZATION.md)

- 最佳消融結果（2026-06-08）
  - 將 stuck-memory 的 no-gain 從「直接停機」改為「記錄並 cooldown 後繼續探索」，對 Gadael 幫助最大（line coverage 從 ~13% 提升到 ~17%）。
  - 詳細筆記：[2026-06-08 Best Ablation Result](aiguide_standalone/docs/experiments/2026-06-08/2026-06-08_BEST_ABLATION_RESULT.md)

## 驗證數據（重點數字）

- 4gaboards（短跑 smoke）：step1 `25.00%`、step2 `25.51%`、step3 `30.96%`、step4 `31.26%`（見 2026-06-16 筆記）
- Gadael（消融前後對比）：`13.01%` → `17.30%` line coverage（見 2026-06-08 筆記）
- Gadael（近期短跑 / 最新）：約 `40%` line coverage（見近期 run）
- TimeOff：穩定於 `~62%` line coverage（見 2026-06-10 筆記）

## 截圖（目前狀態）

- 我已檢查工作區內常見的結果路徑，但未找到實際的 screenshot 檔案。6/15 筆記中提到的 `results/20260615/.../screenshot/step_0001.png` 在目前工作區不存在。
- 若需要將截圖嵌入報告：
  1) 在執行 smoke run 後，將 `results/.../screenshot/*.png` 同步回 repo，或
  2) 將對應的圖片路徑或檔案上傳給我，我會替你把圖片以相對路徑插入此報告。

### 截圖佔位與上傳說明

若你有「卡死轉圈圈」的截圖，請將檔案放到對應 run 的 `screenshot` 資料夾，範例路徑（相對於本檔案）為：

`../../../results/20260615/4gaboards/20260615_2137_4gaboards_role-value/screenshot/step_0001.png`

或直接把圖片檔上傳給我，我會替你把圖片插入下方：

示意（占位）圖片：

![spinner-placeholder](../../../results/20260615/4gaboards/20260615_2137_4gaboards_role-value/screenshot/step_0001.png)

（說明：目前工作區內沒有找到該檔；若你上傳或放入上面路徑，我會把它替換為實際截圖並將 TODO 標註為完成。）

## Docker：快速清除 / 快速救援

在多次啟動與測試過程中，舊的相同名稱容器會導致 `Conflict. The container name ... is already in use` 的錯誤。下面是常用的快速清理命令與小心事項：

- 切換到專案目錄後使用 `docker compose down`（建議）

```bash
# 若你使用 compose file：
docker compose -f $AUT_COMPOSE_FILE down --remove-orphans --volumes
```

- 刪除所有已停止容器（安全但會移除所有 exited containers）

```bash
docker container prune -f
```

- 強制移除特定名稱或 pattern 的容器（慎用）

```bash
# 列出匹配名稱
docker ps -a --filter "name=partial_name" --format "{{.ID}} {{.Names}}"
# 強制移除
docker rm -f $(docker ps -a --filter "name=partial_name" -q)
```

- 刪除未使用的影像、volume 與網路（恢復空間）

```bash
docker image prune -f
docker volume prune -f
docker network prune -f
# 或一次性清理（包含 volumes）：
docker system prune -af --volumes
```

- 當遇到 compose 問題（stale fixed-name containers）時的推薦步驟：
  1. `docker compose -f $AUT_COMPOSE_FILE down --remove-orphans --volumes`
  2. 若仍有相同名稱的 container，使用 `docker ps -a` 找到 ID，並 `docker rm -f <id>`
  3. 確認沒有殘留後重新 `docker compose up -d`

小心事項：在執行 `prune` 或 `rm -f` 前，請先檢查 `docker ps -a` 確認不會誤刪重要服務。

若你要我把這些命令加入 `run_aiguide_python.sh` 的啟動前清理步驟，我可以幫你 patch 該 script（會先建立備份）。

## 建議下一步（短期可執行）

1. 針對 4gaboards 執行 10–15 分鐘的 sequential smoke run，確認 coverage 在整段時間是否穩定 ≥ 30%。

```bash
cd /home/maple/AgentOccam/aiguide_standalone
/home/maple/ana/bin/python parallel_launcher.py \
  --launch-mode sequential \
  --profile full+audit \
  --rule-min 2 \
  --planning-min 0 \
  --deep-min 0 \
  --max-steps 60 \
  4gaboards
```

2. 重新跑 Gadael / TimeOff 的 role-value 驗證（短跑），確認 `stuck_virtual_role_window` 是否生效，以及 `#employee` native select 是否解析為真實 id：

```bash
/home/maple/ana/bin/python parallel_launcher.py gadael --profile role-value --rule-min 1 --planning-min 0 --deep-min 0 --max-steps 20
/home/maple/ana/bin/python parallel_launcher.py timeoff --profile role-value --rule-min 1 --planning-min 0 --deep-min 0 --max-steps 20
```

3. 依序落實 `2026-06-15` 中的修復順序：
   - 擴大 early-DONE rejection（tiny-graph 偵測）
   - 對 LLM 空結果採「不接受 DONE、改回復原/重試」策略
   - 在 workflow_opportunity 加入 outcome-based penalty，並監控 family/cluster 的降權效果

## 相關文件（快速連結）

- [2026-06-16 4gaboards Startup and Format Adaptation Fix](aiguide_standalone/docs/experiments/2026-06-16/2026-06-16_4GABOARDS_STARTUP_AND_FORMAT_ADAPTATION_FIX.md)
- [2026-06-15 Sequential Stuck Result Analysis](aiguide_standalone/docs/experiments/2026-06-15/2026-06-15_SEQUENTIAL_STUCK_RESULT_ANALYSIS.md)
- [2026-06-12 Generalized Downweighting Design](aiguide_standalone/docs/experiments/2026-06-12/2026-06-12_GENERALIZED_DOWNWEIGHTING_DESIGN.md)
- [2026-06-10 4gaBoards Launcher Coverage Fix](aiguide_standalone/docs/experiments/2026-06-10/2026-06-10_4GABOARDS_LAUNCHER_COVERAGE_FIX.md)
- [2026-06-10 Gadael / TimeOff Stabilization](aiguide_standalone/docs/experiments/2026-06-10/2026-06-10_GADAEL_TIMEOFF_STABILIZATION.md)
- [2026-06-09 Coverage Comparability Upgrade](aiguide_standalone/docs/experiments/2026-06-09/2026-06-09_COVERAGE_COMPARABILITY_UPGRADE.md)
- [2026-06-08 Best Ablation Result](aiguide_standalone/docs/experiments/2026-06-08/2026-06-08_BEST_ABLATION_RESULT.md)

## Gadael：修復前 / 修復後截圖（來自修 Gadael 時）

下面兩張圖來自你提供的附件，分別為：

- 修復前：空白/白屏畫面（啟動時）
- 修復後：修 `login` 腳本後顯示的 loading spinner（轉圈）

占位圖（我已把連結放入報告；若你同意我會把附件儲存到下列路徑，並把占位替換為實際圖片）

- 修復前（占位）：

![Gadael - 修復前 (white screen)](../../../results/20260616/gadael/20260616_0421_gadael_fix/screenshot/step_0001_gadael_before_fix.png)

- 修復後（占位）：

![Gadael - 修復後 (spinner after login fix)](../../../results/20260616/gadael/20260616_0421_gadael_fix/screenshot/step_0002_gadael_after_login_fix.png)

說明：若你要我把附件寫入 repo，我會把檔案存為：

`results/20260616/gadael/20260616_0421_gadael_fix/screenshot/step_0001_gadael_before_fix.png`
和
`results/20260616/gadael/20260616_0421_gadael_fix/screenshot/step_0002_gadael_after_login_fix.png`


---

報告已自動生成。如需我把截圖內嵌、或將報告存到其他資料夾（例如 `aiguide_standalone/reports/`），請告訴我，我會替你調整並更新 TODO 狀態。 
