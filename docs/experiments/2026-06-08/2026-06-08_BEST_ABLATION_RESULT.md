# 2026-06-08 Best Ablation Result

## 結論

這一輪實驗中，**效果最好的改動不是新增一個更重的策略，而是把 `stuck-memory no-gain` 從「直接停機」改成「記錄後繼續探索」**。

也就是：

- 舊行為：stuck virtual-role task window 沒拿到 coverage gain，就提前結束整場 run。
- 新行為：同樣沒 gain 時，只做 cooldown / 記錄，然後回到正常探索主流程。

這個改動對 **Gadael** 的幫助最明顯，對 **TimeOff** 幾乎沒有負面影響。

## 主要證據

### Gadael：修正後比修正前明顯更好

| Run | 說明 | Runtime | Final line / branch | Pages | Steps |
| --- | --- | ---: | ---: | ---: | ---: |
| `20260607_1953_gadael_role-value_36m_13-13` | 修正前，會被 stuck-memory no-gain 提前停掉 | `35m35s` | `13.01 / 13.07` | `140` | `191` |
| `20260608_1722_gadael_role-value` | 修正後，no-gain 不再直接停機 | `62m43s` | `17.30 / 15.35` | `366` | `780` |

### Gadael 中段與最終對比

| Run | 中段 coverage | 最終 coverage | 判讀 |
| --- | ---: | ---: | --- |
| `20260607_1953` | step `106` 時 `11.42 / 11.37` | step `191` 時 `12.92 / 12.89` | 很快進入停滯，之後提前結束 |
| `20260608_1722` | step `397` 時 `15.16 / 13.34` | step `780` 時 `17.30 / 15.35` | 能撐完整場，後半段仍有成長 |

### TimeOff：維持穩定，沒有被這個修正拖垮

| Run | Runtime | Final line / branch | Pages | Steps |
| --- | ---: | ---: | ---: | ---: |
| `20260607_1952_timeoff_role-value` | `62m59s` | `63.16 / 48.36` | `316` | `462` |
| `20260608_0018_timeoff_role-value` | `62m55s` | `62.56 / 47.10` | `297` | `456` |

這代表：

- TimeOff 還是穩定在 `62%+` line coverage。
- 新修正沒有把 TimeOff 明顯打壞。
- 因此這次改動比較像是「修掉 Gadael 的早停 bug」，而不是「用 TimeOff 成績換 Gadael」。

## 為什麼說這是這輪最有用的消融

雖然這批目錄名稱大多還是 `role-value`，不算多 profile 的大規模橫向 ablation，但從實際效果看，**這次最有價值的變因就是把 stuck-memory no-gain stop 關掉**：

- 它直接解除 Gadael 在 `35m` 左右就被結束的問題。
- 它讓 role/workflow/frontier 後續機制有時間繼續發揮。
- 它沒有明顯破壞 TimeOff 的穩定表現。

所以若要為這輪寫一個最核心的實驗結論，可以寫成：

> The best-performing change in this round was softening the stuck-memory no-gain termination rule.  
> It improved Gadael's one-hour coverage from `13.01%` to `17.30%` line coverage by preventing premature stop, while keeping TimeOff stable above `62%`.

## 仍然要保留的限制

這份結論成立，但要保留幾個前提：

- 這不是多 profile 公平競賽後的冠軍；這更像是同一主策略下的關鍵修正比較。
- Gadael 雖然進步了，但 `17.30%` 仍然不高，表示後面還有 workflow selection、role motivation、form completion、state revisit 等問題。
- TimeOff 穩定，但沒有進一步突破；這次修正主要是讓 Gadael 不要過早死掉。

## 建議後續寫法

如果之後要在論文或 README 裡濃縮這段，可以用下面這句：

> In the latest ablation round, the most effective change was replacing the hard stop after a no-gain stuck-memory window with a soft cooldown-and-resume policy. This change improved Gadael substantially without materially hurting TimeOff.
