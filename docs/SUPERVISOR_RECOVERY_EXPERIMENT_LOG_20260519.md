# Supervisor Recovery Experiment Log - 2026-05-19

這份紀錄整理 Supervisor recovery / structured candidate queue 這輪實驗的結論。重點不是把每個 run 都寫滿，而是保留足夠資訊，讓下一輪知道該調哪裡。

## Goal

- 讓 Supervisor 在發現動作失敗或狀態不合理時，不只回 root，而是提出更結構化的 recovery candidates。
- 測試 structured candidates 是否能補 BFS 爬不到或太慢爬到的區域。
- 確認新功能是否真的有被 launcher 設定並在 runtime 生效。

## Runs

| Run | Setting | TimeOff final/best | NodeBB final/best | Notes |
| --- | --- | ---: | ---: | --- |
| `parallel_20260519_011611` | early candidate queue / root-ish recovery | `41.62 / 31.76` | `53.86 / 29.16` | recovery 有觸發，但偏向 root fallback，效果不穩 |
| `parallel_20260519_020452` | Supervisor OFF control | `49.67 / 35.71` | `55.03 / 28.85` | structured flags 有開，但 Supervisor OFF，所以其實沒有生效；這是重要 control |
| `parallel_20260519_025005` | Supervisor ON + structured candidates ON | `44.00 / 33.78` | `50.67 / 26.35` | structured candidates 確實被 queue / BFS accepted，但兩邊都比 control 差 |

主要結果資料：

- TimeOff structured run: `aiguide_standalone/results/20260519/timeoff/20260519_0250_timeoff`
- NodeBB structured run: `aiguide_standalone/results/20260519/nodebb/20260519_0250_nodebb`
- 對照 control: `aiguide_standalone/results/20260519/timeoff/20260519_0204_timeoff`, `aiguide_standalone/results/20260519/nodebb/20260519_0205_nodebb`

## What Worked

- Launcher / runtime wiring 是有效的。Supervisor ON 時，`supervisor_reports.json` 有記錄，logs 也能看到 `BFS accepted recovery candidate`。
- Structured candidates 不是 dead code。TimeOff 和 NodeBB 都有 parent / sibling / frontier / state 類 candidate 被產生與接受。
- GUI 已補上 Supervisor Tool、Candidate Queue、Structured Cand、TTL、Max 等欄位，並加了 Supervisor OFF 時的 warning。

## What Got Worse
 

## Current Hypothesis

Structured recovery 本身有價值，但目前 policy 太 aggressive。

合理的角色應該是：

- Supervisor 提案，不直接主導 BFS。
- Recovery candidate 只能拿一次短窗口驗證機會。
- 如果沒有 coverage gain、state novelty、或 frontier expansion，就要 cooldown 同 target / same family。
- sibling / parent candidate 應該被降權；只有高 novelty 或明確修復前一個失敗動作時才進高 priority。

## Next TODO

1. 降低 structured candidate priority：預設放 tier 2；只有 immediate failure recovery 或高 novelty 才進 tier 1。
2. 加 one-shot verification：candidate 被接受後，若短時間無收益，記錄 negative evidence。
3. 加 family accept cap：同一 family 在一個窗口內只能吃少量 recovery candidates。
4. 加 recovery outcome log：每個 accepted candidate 後面標記是否帶來 coverage / frontier / state gain。
5. 保留 ablation switch：不要把 structured recovery 當預設穩定功能，先當實驗功能。

## Recommended Next Run

先跑小消融，不要直接 full aggressive：

```bash
cd /home/maple/AgentOccam/aiguide_standalone
/home/maple/ana/bin/python parallel_launcher.py timeoff nodebb \
  --timeout-min 30 \
  --max-steps 900 \
  --enable-supervisor-tool \
  --supervisor-candidate-ttl-steps 12 \
  --supervisor-structured-max-candidates 2
```

若下一版完成 priority / cooldown 修正，再比較三組：

- Supervisor OFF control
- Supervisor ON, structured OFF
- Supervisor ON, structured ON with low priority + one-shot cooldown

## Decision

這輪不應解讀成「Webgraph / structured state 沒用」。比較準確的結論是：結構訊號能找到候選，但目前缺少收益驗證與注意力約束，所以會把 BFS 帶偏。下一步優先修 policy，而不是再加更多 candidate 類型。
