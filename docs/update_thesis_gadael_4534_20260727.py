from __future__ import annotations

from docx import Document

from update_thesis_latest_results_and_architecture_20260727 import (
    COVERAGE_CURVE,
    TARGET,
    find_prefix,
    replace_inline_image,
    set_cell_text,
    set_caption,
    set_lead,
    set_table_caption,
    set_text,
    set_update_fields,
)


def main() -> None:
    doc = Document(TARGET)

    set_text(
        find_prefix(doc, "在現代 Web 應用的自動化 GUI 測試中"),
        "在現代 Web 應用的自動化 GUI 測試中，程式碼覆蓋率的主要困難不只是"
        "造訪頁面數量，而是能否完成具有前置條件的多步工作流，例如建立資料、"
        "編輯、送出與驗證。本文提出 CovWebAgent，以規則式探索為主要執行方式，"
        "並以結構化頁面觀察、Web 狀態圖、任務規劃樹及資源池維持跨頁面的工作流"
        "狀態。當系統偵測到可執行工作流或探索停滯時，才啟用覆蓋率導向任務規劃"
        "或 LLM 導引的探索優先序調整；表單處理則透過跨表單識別碼重用、行內編輯、"
        "表單優先探索與送出前完整性檢查，提高深層伺服器邏輯的可達性。實驗採六個"
        "開源 Web 應用、一小時預算與固定覆蓋率分母。以各 AUT 所選的一次完整 "
        "online-attention 系列執行計算（Gadael 採近期細部設定中伺服器端行覆蓋率"
        "最高的完整執行），CovWebAgent 的平均行覆蓋率為 51.95%。在可直接比較的"
        "受測應用中，多數數值持平或高於既有方法；但本文主結果目前為單次執行"
        "（n=1），且 Gadael 僅量測伺服器端原始碼，因此不將小幅差異解讀為統計上"
        "的優越性。消融結果顯示，兩個 LLM 輔助模組的增益主要集中於工作流密集的 "
        "Parabank，且同時啟用並無加成；跨應用最明顯的覆蓋率來源則是規則式的"
        "深層表單處理機制。",
    )
    set_text(
        find_prefix(doc, "A major obstacle to code coverage"),
        "A major obstacle to code coverage in automated GUI testing of modern web "
        "applications is not merely the number of pages visited, but whether multi-step "
        "workflows with prerequisites can be completed. This thesis presents CovWebAgent, "
        "a coverage-guided web exploration agent whose primary executor is rule based. "
        "The system maintains structured page observations, a web-state graph, a task-"
        "planning tree, and a resource pool to preserve workflow state across pages. "
        "Coverage-directed task planning and LLM-guided exploration reprioritization are "
        "invoked only when executable workflows or stagnation signals are detected. "
        "Cross-form identifier reuse, inline editing, form-focused exploration, and pre-"
        "submission completeness checks improve access to deep server-side logic. "
        "Experiments use six open-source web applications, a one-hour budget, and fixed "
        "coverage denominators. Across one selected completed run from the online-"
        "attention configuration family for each application (with Gadael using the "
        "highest server-source result among its recent fine-setting runs), CovWebAgent "
        "achieves a mean line coverage of 51.95%. Its reported values match or exceed "
        "prior methods on most directly comparable applications; however, the primary "
        "results are currently single runs (n=1), and Gadael is measured only over "
        "server-side source code. Small differences are therefore not interpreted as "
        "statistically significant superiority. Ablation results show that the gains of "
        "the two LLM-assisted modules are concentrated in the workflow-heavy Parabank "
        "application and are not additive when both modules are enabled. Across "
        "applications, the clearest coverage drivers are the rule-based mechanisms for "
        "completing deep form workflows.",
    )

    set_text(
        find_prefix(doc, "本章區分主要結果與探索性消融。", start=330),
        "本章區分主要結果與探索性消融。RQ3 主表與圖 5.1 採各 AUT 在 "
        "online-attention 系列設定下所選的一次一小時預算完整執行（n=1）。"
        "Realworld 與 TimeOff 使用 broad-auto 變體；4gaBoards、Parabank 與 "
        "Agilefant 使用最新可比的標準 online-attention 完整執行；Gadael 則選用"
        "近期細部設定系列中，server-source-only 行覆蓋率最高的完整執行"
        "（2026-07-20，45.34%）。先前整理的三次平均屬較舊結果，本版不再納入"
        "主表。消融表若只有單次量測亦明確標示 n=1，所有單次差異只用於描述效果"
        "大小與趨勢，不作統計顯著或跨應用泛化的結論。",
    )
    set_text(
        find_prefix(doc, "主度量為固定分母下的行覆蓋率", start=330),
        "主度量為固定分母下的行覆蓋率、分支覆蓋率及覆蓋率隨時間變化。"
        "CovWebAgent 採各 AUT 所選的一小時完整單次執行（n=1）；TEMAC 欄位則"
        "保留其論文所報告的一小時、三次重複平均，因此兩者是跨研究且統計單位"
        "不對稱的數值比較。比較規則包括：（1）同一受測應用須使用相同原始碼版本、"
        "插樁範圍與固定分母；（2）server-source-only 與 whole-app 不直接比較；"
        "（3）每次執行記錄 profile、最後生效旗標、模型、API 配額、登入初始化與"
        "覆蓋率檢查點；（4）若 LLM 模組未實際觸發或因配額失敗，該次結果不能"
        "歸因於該模組；（5）n=1 不估計執行間變異，不以小幅差異宣稱優越性。",
    )
    set_text(
        find_prefix(doc, "實驗原先規劃每一「AUT × profile」", start=330),
        "實驗原先規劃每一「AUT × profile」重複三次；本版主結果依目前可追溯且"
        "較新的完整資料，改報各 AUT 所選的一次 online-attention 系列執行"
        "（n=1；Realworld 與 TimeOff 為 broad-auto 變體；Gadael 依近期細部"
        "設定系列的最高 server-source-only 終值選取）。平行執行、記憶體守衛與"
        "逐 AUT 即時監控由 agent-launcher 管理（§4.4），並逐次記錄旗標、模型／"
        "quota 狀態與覆蓋率 checkpoint，供結果之事後歸因與可重現性檢核。後續"
        "仍須以相同版本與組態補足重複實驗。",
    )
    set_text(
        find_prefix(doc, "主要比較採一小時預算。", start=330),
        "主要比較採一小時預算。RQ3 主表目前每個受測應用報告一筆所選完整執行"
        "（n=1），且表 5.3 與圖 5.1 使用同一批 run；舊的三次平均不與本批結果"
        "混用。30 分鐘執行只用於診斷或功能確認，不納入 RQ3 主表。",
    )

    set_lead(
        find_prefix(doc, "表單優先探索消融。", start=390),
        "表單優先探索消融。",
        "此處比較同一組單因子消融的參考執行與關閉功能後的執行。以 Gadael "
        "為例，開啟表單優先探索時，行覆蓋率為 45.5%、分支覆蓋率為 27.2%，"
        "共探索 32 頁；關閉後雖探索 40 頁，行與分支覆蓋率卻降至 36.8% 與 "
        "17.8%。45.5% 是該消融組的參考執行；表 5.3 的 45.34% 則來自近期"
        "細部設定系列中 server-source-only 終值最高的 online-attention 完整執行。"
        "兩者皆為 n=1，但執行日期、設定與比較目的不同，不可相互替代。此結果"
        "表示頁面數量不能代表探索深度；開啟該機制時，代理會持續補齊並送出"
        "多欄位表單，因而執行建立、更新及驗證分支。關閉後，代理更常離開尚未"
        "完成的表單，增加了頁面數量，卻沒有觸發對應的後端寫入邏輯。",
    )
    set_table_caption(
        find_prefix(doc, "表 5.3　RQ3 主結果", start=400),
        "表 5.3　RQ3 主結果：各 AUT 行覆蓋率（%）。既有方法取自 TEMAC "
        "Table III（三次平均）；CovWebAgent 為所選完整單次執行（n=1；"
        "Gadael 採近期細部設定的最高 server-source-only 結果）",
    )
    set_lead(
        find_prefix(doc, "整體結果。", start=400),
        "整體結果。",
        "六個所選完整單次執行的平均行覆蓋率為 51.95%，TEMAC 論文報告值為 "
        "49.71%。相對 TEMAC，Realworld、4gaBoards、TimeOff、Parabank 與 "
        "Agilefant 的數值差異分別為 +4.12、+3.82、+3.19、+2.79 與 +1.75 "
        "個百分點；Gadael 為 −2.19 個百分點，六個 AUT 的數值平均差為 +2.24 "
        "個百分點。Gadael 僅計算伺服器端原始碼，4gaBoards 亦使用較低可比性的"
        "量測方式；此外，CovWebAgent 為 n=1，TEMAC 則是三次平均。因此較可信"
        "的結論是目前單次結果在多數可比較應用中達到相近或較高的數值，而不是"
        "已證明全面優於 TEMAC。",
    )
    set_text(
        find_prefix(doc, "圖 5.1 直接由表 5.3", start=400),
        "圖 5.1 由六筆所選 run 的 coverage_history.json 重畫。Realworld 約在 "
        "3.2 分鐘達到其歷史終值的 95%；4gaBoards 約為 13.8 分鐘，Parabank、"
        "Agilefant 與 TimeOff 約為 20.4、21.2 與 22.9 分鐘；Gadael 所選 run "
        "的全應用歷史則約在 43.0 分鐘達到 45.81% 終值的 95%。Gadael 主表採"
        "同一 run 在 coverage.json 中另存的 server-source-only 終值 45.34%，"
        "因日誌未保存此口徑的逐時檢查點，圖中以星號標示該終值，不虛構其時間"
        "序列。4gaBoards、Parabank 與 Agilefant 的最後一次增益均接近 59 至 "
        "60 分鐘，表示後期仍能找到少量新路徑。這些曲線描述的是單次執行，不"
        "代表重複實驗的平均趨勢。",
    )
    set_caption(
        find_prefix(doc, "圖 5.1　六個 AUT", start=400),
        "圖 5.1　六個 AUT 所選完整單次執行之行覆蓋率–時間曲線"
        "（online-attention 系列，n=1；Gadael 星號為同一 run 的 "
        "server-source-only 主表終值）",
    )
    set_text(
        find_prefix(doc, "曲線保留各 coverage history", start=400),
        "曲線保留各 coverage history 實際存在的檢查點，不對缺少的區段插值；"
        "因此 Parabank 曲線從該次日誌的第一個已保存檢查點（約 12.8 分鐘）開始。"
        "Gadael 的線條是同一所選 run 的全應用歷史（終值 45.81%），星號才是主表"
        "採用的伺服器端終值 45.34%；兩種口徑不混算。單次曲線可說明增益發生的"
        "時間位置，但不能據此推定各應用的穩定上限。",
    )
    set_table_caption(
        find_prefix(doc, "表 5.4　各 AUT", start=400),
        "表 5.4　各 AUT 所選完整單次執行的後期覆蓋限制與主要難度來源"
        "（*Gadael 為 server-source-only；屏障 i–v 對應本節分析）",
    )
    set_lead(
        find_prefix(doc, "據此回答 RQ3。", start=400),
        "據此回答 RQ3。",
        "CovWebAgent 六筆所選完整單次執行的平均行覆蓋率為 51.95%，數值上高於 "
        "TEMAC 論文的 49.71%；在量測範圍較一致的應用中，多數單次結果亦較高。"
        "然而，TEMAC 無法在相同環境重跑，雙方統計單位不同，Gadael 與 "
        "4gaBoards 具有量測範圍限制，NodeBB 的 CrawlGuider 值亦為估計。因此，"
        "本文結論限定為 CovWebAgent 在目前協定下呈現具競爭力的單次結果，不"
        "宣稱已達統計上的全面優越性。",
    )
    set_lead(
        find_prefix(doc, "比較可重現性。", start=420),
        "比較可重現性。",
        "TEMAC 未公開程式碼，本文只能引用其論文數值。不同原始碼版本、插樁範圍"
        "與環境可能影響絕對覆蓋率，因此跨研究的小幅差異應保守解讀。Gadael 的 "
        "server-source-only 與 4gaBoards 的較低可比性量測另構成限制。主結果採"
        "一小時、所選完整單次執行（n=1），並以結果 manifest 保存實際 run 路徑、"
        "歷史口徑與報告口徑；Gadael 另明載其依近期細部設定最高結果選取。本批另"
        "含 broad-auto 與標準 online-attention 兩種變體，組態差異也須與執行間"
        "變異分開解讀。後續須補足相同版本與組態的重複實驗。",
    )
    set_lead(
        find_prefix(doc, "主要發現。", start=430),
        "主要發現。",
        "CovWebAgent 六筆所選完整單次執行的平均行覆蓋率為 51.95%。兩個 LLM "
        "輔助模組在 Parabank 各自帶來明顯增益，但同時啟用沒有加成，且在另外"
        "兩個消融應用的效果接近雜訊。行內編輯與表單優先探索呈現最大的單應用"
        "差異，說明完成實際寫入工作流比單純增加頁面數更重要。由於主結果與部分"
        "消融皆為 n=1，且 Gadael 與 4gaBoards 的量測範圍受限，本文將結論限定"
        "為目前資料支持的效果大小與趨勢。",
    )

    main_table = doc.tables[10]
    main_values = ["84.33", "42.35", "63.49", "45.34", "35.79", "40.42"]
    for row, value in enumerate(main_values, start=1):
        set_cell_text(main_table.cell(row, 6), value)
    set_cell_text(main_table.cell(7, 6), "51.95")

    limits_table = doc.tables[11]
    limit_values = ["≈84.3", "≈63.5", "≈42.4", "≈45.3*", "≈35.8", "≈40.4"]
    for row, value in enumerate(limit_values, start=1):
        set_cell_text(limits_table.cell(row, 1), value)

    replace_inline_image(
        doc,
        "/word/media/image25.png",
        COVERAGE_CURVE,
        width_inches=6.5,
    )

    toc_updates = {
        "表 5.4  各 AUT 最新完整單次執行的後期覆蓋限制與主要難度來源":
            "表 5.4  各 AUT 所選完整單次執行的後期覆蓋限制與主要難度來源",
        "圖 5.1  六個 AUT 最新完整單次執行之行覆蓋率–時間曲線":
            "圖 5.1  六個 AUT 所選完整單次執行之行覆蓋率–時間曲線",
    }
    for paragraph in doc.paragraphs[:160]:
        if paragraph.text in toc_updates:
            set_text(paragraph, toc_updates[paragraph.text])

    set_update_fields(doc)
    doc.save(TARGET)
    print(f"updated Gadael result in thesis: {TARGET}")


if __name__ == "__main__":
    main()
