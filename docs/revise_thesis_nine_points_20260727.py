from __future__ import annotations

import re
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn

from update_thesis_latest_results_and_architecture_20260727 import (
    ARCHITECTURE,
    COVERAGE_CURVE,
    TARGET,
    find_prefix,
    replace_inline_image,
    set_caption,
    set_cell_text,
    set_lead,
    set_row_font_size,
    set_table_caption,
    set_text,
    set_update_fields,
)


BASE = Path(__file__).resolve().parent
GENERIC_METHOD = (
    BASE / "paper" / "figures" / "representative_two_stage_method_20260727.png"
)
RULE_FIRST_FORM = (
    BASE / "paper" / "figures" / "rule_first_form_execution_20260728.png"
)
SOURCE = BASE / (
    "覆蓋率導向之_LLM_代理人於網頁應用程式探索之研究_final_"
    "本輪修改前備份_20260727_九點校訂前.docx"
)


def remove_paragraph(paragraph) -> None:
    parent = paragraph._p.getparent()
    if parent is not None:
        parent.remove(paragraph._p)


def remove_table_row(table, index: int) -> None:
    table._tbl.remove(table.rows[index]._tr)


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def replace_visible_text(doc: Document) -> None:
    """Replace opaque or region-specific terms outside verbatim prompt text."""
    replacements = [
        ("技術棧", "實作環境"),
        ("全棧", "前後端整體"),
        ("堆疊提示詞", "層層疊加的提示詞"),
        ("複雜堆疊", "複雜架構組合"),
        ("代理堆疊", "代理組合"),
        ("配置", "設定"),
        ("落地為", "儲存為"),
        ("閉環", "回饋循環"),
        ("widget-type", "元件類型"),
        ("操作 recipe", "操作流程"),
        ("create step-plan recipe", "建立步驟規劃流程"),
        ("互動 recipe", "互動流程"),
        ("spinner", "載入指示畫面"),
        ("Modal", "彈出視窗"),
        ("UI-TARS actor", "UI-TARS 執行元件"),
        ("機會 score", "機會分數"),
        ("日誌", "記錄檔"),
        ("log／快照", "紀錄檔／快照"),
        ("覆蓋率／trace 評估", "覆蓋率／執行軌跡評估"),
        ("runtime 參數化", "執行期間參數設定"),
        ("程序群組", "處理程序群組"),
        ("程序狀態", "處理程序狀態"),
        ("平臺值", "目前觀察到的穩定值"),
        ("online-attention profile", "online-attention 設定組"),
        ("resource-chain profile", "resource-chain 設定組"),
        ("profile 層", "設定組層"),
        ("profile 組合", "設定組組合"),
        ("profile 預設值", "設定組預設值"),
        ("五個 profile", "五個設定組"),
        ("單模組 profile", "單模組設定組"),
        ("參考 profile", "參考設定組"),
        ("指定 profile", "指定設定組"),
        ("各 profile", "各設定組"),
        ("命名 profile", "命名設定組"),
        ("run profile", "執行設定組"),
        ("Run profile", "執行設定組"),
        ("Profile", "設定組"),
    ]

    appendix_c = find_prefix(doc, "附錄 C.", start=450)
    for paragraph in doc.paragraphs:
        if paragraph._p is appendix_c._p:
            break
        old = paragraph.text
        new = old
        for source, target in replacements:
            new = new.replace(source, target)
        new = new.replace(
            "目前觀察到的目前觀察到的穩定值", "目前觀察到的穩定值"
        )
        if new != old:
            set_text(paragraph, new)

    # Tables 0--14 contain thesis prose or code anchors. Table 15 and later
    # reproduce prompt terminology and should stay verbatim.
    for table in doc.tables[:15]:
        for row in table.rows:
            for cell in row.cells:
                old = cell.text
                new = old
                for source, target in replacements:
                    new = new.replace(source, target)
                new = new.replace(
                    "目前觀察到的目前觀察到的穩定值", "目前觀察到的穩定值"
                )
                if new != old:
                    set_cell_text(cell, new)


def replace_prose_operators(doc: Document) -> None:
    """Spell out symbolic relations in prose while preserving run formatting."""
    prompt_tables = find_prefix(doc, "表 C.4", start=450)
    replacements = [
        ("button[type=\"button\"] navbar toggle", "type 屬性為 button 的一般導覽按鈕"),
        ("producer→consumer", "生產者至消費者"),
        ("new ui_hash → 新增", "發現新的 ui_hash 時，新增"),
        (
            "新 ui_hash ≠ 舊或出現成功訊號 → 標記 success",
            "新的 ui_hash 與原值不同，或出現成功訊號時，標記為 success",
        ),
        (
            "無狀態轉移或出現錯誤 → nav_fail_weight++",
            "無狀態轉移或出現錯誤時，提高 nav_fail_weight",
        ),
        ("storyId=42→STORY", "storyId 為 42 時歸入 STORY"),
        ("fromAccountId→ACCOUNT", "fromAccountId 歸入 ACCOUNT"),
        ("fromAccountId→account", "fromAccountId 對應 account"),
        ("payee.account→account", "payee.account 對應 account"),
        ("id→欄位配對", "識別碼與欄位配對"),
        (
            "ID → 擷取入 ACCOUNT 桶 → 之後",
            "ID，先擷取至 ACCOUNT 類別，之後",
        ),
        ("擷取→配對→重用", "擷取、配對與重用"),
        (
            "切換等價類→瀏覽器狀態重設重放→觸發探索優先序調整",
            "依序切換等價類、重設並重放瀏覽器狀態，最後觸發探索優先序調整",
        ),
        ("受測應用 × profile × 重複次數", "受測應用、設定組與重複次數"),
        ("AUT × profile", "受測應用與設定組的每一組合"),
        ("策略 × 受測應用", "策略與受測應用的交叉組合"),
        ("2×2 LLM 輔助模組因子設計", "兩因子四組合的 LLM 輔助模組設計"),
        ("2×2 因子", "兩因子四組合"),
        ("2×2 消融", "兩因子四組合消融"),
        ("論文概念 → 程式碼錨點", "論文概念與程式碼錨點"),
        ("≥2", "至少兩個"),
        ("≤3", "最多三個"),
        ("≤2", "最多兩個"),
        ("±4", "正負四"),
        ("+383 行", "新增 383 行"),
        ("*Gadael", "Gadael"),
        (" ＋ ", "與"),
        (" + ", "與"),
        ("＋", "與"),
    ]

    for paragraph in doc.paragraphs:
        if paragraph._p is prompt_tables._p:
            break
        is_english = not re.search(r"[\u3400-\u9fff]", paragraph.text)
        for run in paragraph.runs:
            original = run.text
            text = original
            text = text.replace(
                "n=1",
                "one selected run per application"
                if is_english
                else "樣本數為一",
            )
            for source, target in replacements:
                text = text.replace(source, target)
            # These fallbacks are only for prose variants not covered above.
            text = text.replace("→", " to " if is_english else "至")
            text = text.replace("≠", " differs from " if is_english else "不同於")
            text = text.replace("≥", " at least " if is_english else "至少")
            text = text.replace("≤", " at most " if is_english else "至多")
            text = text.replace("±", " plus or minus " if is_english else "正負")
            text = text.replace("×", " by " if is_english else "乘")
            if text != original:
                run.text = text

        # TOC entries are stored in hyperlink runs, which python-docx does not
        # expose through paragraph.runs.  Update their displayed text too.
        for node in paragraph._p.xpath(".//w:hyperlink//w:t"):
            text = node.text or ""
            for source, target in replacements:
                text = text.replace(source, target)
            text = text.replace("→", "至")
            text = text.replace("×", "乘")
            node.text = text

    # Rewrite the few notation-heavy passages as natural prose.  This also
    # avoids awkward wording when a symbol sat across multiple Word runs.
    set_text(
        find_prefix(doc, "值得強調的是，這種", start=180),
        "值得強調的是，這種由生產者到消費者的資源前置條件推理能力，"
        "於第五章以「僅預先植入登入帳號、不預先建立任何其他業務資料」"
        "之實驗設置加以驗證。代理人必須自行反推並先行產生下游頁面所需"
        "的資源，例如先建立貼文再回到其檢視頁，而非操作預置資料（見 5.1）。",
    )
    set_lead(
        find_prefix(doc, "節點：", start=200),
        "節點：",
        "發現新的 ui_hash 時，新增 StateNode(ui_hash, url, "
        "captured_resources)；captured_resources 記錄此頁抽取到的"
        "資源提示，例如出現 ACCOUNT_ID 的選單。",
    )
    set_lead(
        find_prefix(doc, "成功邊：", start=200),
        "成功邊：",
        "送出後，若新的 ui_hash 與原值不同，或出現成功訊號，便標記為 "
        "success，並把成功的動作 payload 存於邊上供重訪重用。",
    )
    set_lead(
        find_prefix(doc, "失敗／無後續收益的狀態：", start=200),
        "失敗或無後續收益的狀態：",
        "無狀態轉移或出現錯誤時，提高 nav_fail_weight；權重過高的邊"
        "會在待探索頁面佇列評分中被降權，反覆無收益的節點則標記為"
        "低優先序狀態。",
    )
    set_lead(
        find_prefix(doc, "擷取（rule-based）：", start=220),
        "擷取（rule-based）：",
        "_harvest_real_ids_from_page 從頁面 URL、href／action 連結與"
        "選單選項掃出真實 ID，並依型別分組。辨識依據是通用的 ID 後綴"
        "慣例，例如 storyId 為 42 時歸入 STORY，fromAccountId 歸入 "
        "ACCOUNT；系統不使用領域名詞對照表。擷取結果寫入每次執行的 "
        "_resource_id_pool，並儲存為 logs/resource_id_pool.json。",
    )
    set_lead(
        find_prefix(doc, "配對（rule", start=220),
        "配對（rule 與 LLM）：",
        "後續表單欲填某識別欄位時，_identity_role_key 以欄位名的終端 "
        "token 為鍵，取用資源池中同角色的真實值，例如 fromAccountId "
        "與 payee.account 均對應 account。若目標是一般化的 reference "
        "欄位，則由既有第二階段的 LLM 完成識別碼與欄位配對。",
    )
    set_lead(
        find_prefix(doc, "Worked example（Parabank）：", start=220),
        "範例（Parabank）：",
        "開戶頁的 fromAccountId 選單提供真實帳號 ID。系統先將其擷取至 "
        "ACCOUNT 類別，之後 billpay 的 payeeAccount 文字欄位再以同角色"
        "鍵取回該 ID，而非填入合成的 test。這完成了先前因缺少既有帳號"
        "而受阻的交易工作流（圖 3.7）。",
    )
    set_caption(
        find_prefix(doc, "圖 3.7", start=220),
        "圖 3.7　細化填值層 (a) 的擷取、配對與重用流程",
    )
    set_text(
        find_prefix(doc, "當前 URL/族", start=240),
        "當前 URL 與頁面群組、觸發原因、即時覆蓋率、精簡結構化觀察器"
        "快照（頁面類型與最多十個元素）、圖脈絡（高收益與低收益頁面"
        "群組及注意力 notes），以及近期注意力統計；另記錄已加權的"
        "歷史，以避免重複加權同一目標。",
    )
    set_text(
        find_prefix(doc, "為此，CovWebAgent 加入", start=250),
        "為此，CovWebAgent 加入瀏覽器狀態重設"
        "（STATE_CHANGE_CONTEXT_REFRESH）。每累積 N 次已提交的寫入，"
        "系統會刻意丟棄 cookie 與 HTTP 快取並重新進入 AUT，強制伺服器"
        "依演化後的世界狀態重新渲染重訪頁面；登入狀態不還原，並由 "
        "auth guard 於下一步重新登入。實測曾在單次重新整理後新增 "
        "383 行覆蓋。",
    )
    set_text(
        find_prefix(doc, "hot-session 重訪", start=250),
        "hot-session 重訪因快取或沿用同一 session 而沒有新增覆蓋；"
        "瀏覽器狀態重設則每累積 N 次提交後丟棄 cookie 與快取並重新"
        "進入，促使伺服器依演化後的狀態重新渲染頁面。",
    )
    set_lead(
        find_prefix(doc, "受阻頁面佇列", start=280),
        "受阻頁面佇列啟動與切換前保存。",
        "目前角色或登入狀態無法到達的高價值目標會先被保存；角色或"
        "登入狀態改變並解除阻擋後，系統會優先啟動這些目標。",
    )
    set_lead(
        find_prefix(doc, "RQ1（策略貢獻）。", start=320),
        "RQ1（策略貢獻）。",
        "單一恆常開啟且不含 AUT 特定識別字的策略集，是否能跨各 AUT "
        "的不同表現形式控制同一組通用失效型態；亦即，每條策略是否"
        "能遷移至至少兩個異質 AUT？",
    )
    set_lead(
        find_prefix(doc, "RQ2（模組貢獻）。", start=320),
        "RQ2（模組貢獻）。",
        "（a）在兩因子四組合的 LLM 輔助模組設計中，覆蓋率導向任務"
        "規劃與 LLM 導引的探索優先序調整各自帶來多少覆蓋率增益，"
        "兩者能否疊加？（b）移除哪一個模組時覆蓋率降幅最大？",
    )
    set_text(
        find_prefix(doc, "本章區分主要結果與探索性消融。", start=320),
        "本章區分主要結果與探索性消融。RQ3 主表與圖 5.1 採各 AUT 在 "
        "online-attention 系列設定下所選的一次一小時完整執行。"
        "Realworld 與 TimeOff 使用 broad-auto 變體；4gaBoards、Parabank "
        "與 Agilefant 使用最新可比的標準 online-attention 完整執行；"
        "Gadael 則選用近期細部設定系列中，server-source-only 行覆蓋率"
        "最高的完整執行（2026-07-20，45.34%）。先前整理的三次平均屬"
        "較舊結果，本版不再納入主表。所有單次差異只用於描述效果大小"
        "與趨勢，不作統計顯著或跨應用泛化的結論。",
    )
    set_text(
        find_prefix(doc, "主度量為固定分母下", start=340),
        "主度量為固定分母下的行覆蓋率、分支覆蓋率及覆蓋率隨時間變化。"
        "本文為每個 AUT 報告一次所選的一小時完整執行；既有方法欄位"
        "則採公開文獻報告值，統計單位可能不同。比較時要求相同應用"
        "版本、插樁範圍與固定分母；server-source-only 與 whole-app "
        "不直接比較。每次執行均保存設定組、最後生效旗標、模型、配額、"
        "登入初始化與覆蓋率檢查點。單次量測無法估計執行間變異，也不"
        "以小幅差異宣稱優越性。",
    )
    factor_heading = find_prefix(doc, "2乘2 因子", start=340)
    set_text(factor_heading, "兩因子四組合（皆建構於 role-value 之上）：")
    factor_heading.runs[0].bold = True
    set_text(
        find_prefix(doc, "以憑證 bootstrap 腳本", start=350),
        "以憑證 bootstrap 腳本僅植入登入帳號，而不預置貼文、專案、"
        "交易等其他業務資料（§5.2）。此設置迫使代理自行反推由生產者"
        "到消費者的資源鏈，方能覆蓋下游邏輯，使覆蓋率增益歸因於代理"
        "的資源依賴推理，而非資料預先注入。",
    )
    set_text(
        find_prefix(doc, "實驗原先規劃每一", start=350),
        "實驗原先規劃讓每一組受測應用與設定組重複執行三次；本版主"
        "結果依目前可追溯且較新的完整資料，改報各 AUT 所選的一次 "
        "online-attention 系列執行。Realworld 與 TimeOff 採 broad-auto "
        "變體；Gadael 則選用近期細部設定系列中最高的 server-source-only "
        "終值。後續仍須以相同版本與組態補足重複實驗。",
    )
    set_text(
        find_prefix(doc, "主要比較採一小時預算。", start=350),
        "主要比較採一小時預算。RQ3 主表目前為每個受測應用報告一筆"
        "所選完整執行，且表 5.3 與圖 5.1 使用同一批執行資料；舊的"
        "三次平均不與本批結果混用。三十分鐘執行只用於診斷或功能"
        "確認，不納入 RQ3 主表。",
    )
    ablation_heading = find_prefix(doc, "5.6.1", start=350)
    set_text(
        ablation_heading,
        "5.6.1  消融 A：兩因子四組合的 LLM 輔助模組設計"
        "（回答 RQ2a：兩個 LLM 輔助模組各自帶來多少增益、能否疊加？）",
    )
    ablation_heading.runs[0].bold = True
    set_text(
        find_prefix(doc, "消融 A 以 Parabank", start=350),
        "消融 A 以 Parabank、Agilefant 與 4gaBoards 的五個設定組比較"
        "兩個 LLM 因子，因為目前只有這三個應用具有完整的設定組組合"
        "資料。各應用先比較 role-value 與兩個單模組設定組，再以 "
        "full-llm 檢查交互作用；dom-baseline 僅作為較低功能的參考值。"
        "其餘受測應用尚未完成相同矩陣，因此不宣稱六個應用皆已完成"
        "兩因子四組合消融。",
    )
    set_table_caption(
        find_prefix(doc, "表 5.1", start=350),
        "表 5.1　消融 A 的兩因子四組合 LLM 輔助模組設計：以 role-value "
        "為共同基底，依覆蓋率導向任務規劃與探索優先序調整兩項因子"
        "的開關組成四種組態；dom-baseline 另作為無導引下限。",
    )
    set_text(
        find_prefix(doc, "消融 C 以", start=360),
        "消融 C 以策略與受測應用的交叉組合檢查泛化，而不是把每個"
        "應用的修正視為獨立方法。若移除同一策略後，至少兩個異質"
        "應用都出現大於執行間變異的覆蓋率下降，才視為跨應用證據。"
        "目前多數格只有一次量測，且差異落在雜訊範圍，因此本節僅能"
        "報告未觀察到穩定跨應用效果，不能據此宣稱策略已完成泛化驗證。",
    )
    set_text(
        find_prefix(doc, "本次在 Parabank", start=360),
        "本次在 Parabank、Agilefant 與 4gaBoards 對五項策略進行單因子"
        "移除。各關閉值均以 VERIFY 記錄檔確認生效。表 5.2 顯示，多數"
        "差異的絕對值不超過一個百分點；最大差異為移除 page-group-local "
        "策略後 Parabank 約增加 2.1 個百分點，仍小於該應用約正負四個"
        "百分點的執行間變異。由於每格只有一次量測，結果只能表示目前"
        "沒有觀察到穩定的個別策略效果。",
    )
    set_table_caption(
        find_prefix(doc, "表 5.2", start=360),
        "表 5.2　消融 C：策略移除後相對於參考組的行覆蓋率差異，以"
        "百分點表示。正值表示移除後覆蓋率增加，負值表示下降。每格"
        "只有一次量測；Parabank 的執行間變異約為正負四個百分點，"
        "因此表中差異均只作趨勢描述。",
    )
    set_table_caption(
        find_prefix(doc, "表 5.3 RQ3 主結果", start=380),
        "表 5.3　RQ3 主結果：各 AUT 行覆蓋率（%）。既有方法數值取自"
        "公開文獻；CovWebAgent 為所選完整單次執行；Gadael 為近期細部"
        "設定中最高的 server-source-only 完整結果。",
    )
    set_lead(
        find_prefix(doc, "整體結果。", start=380),
        "整體結果。",
        "六個所選完整單次執行的平均行覆蓋率為 51.95%。在六個應用"
        "中，有五個達到或高於表中相對應的最高公開參考值；Gadael "
        "較低，且其主結果僅計算伺服器端原始碼。由於本文對每個應用"
        "只選用一次執行，且量測範圍不完全一致，這項比較只用於描述"
        "數值位置，不作統計上的優越性主張。",
    )
    set_text(
        find_prefix(doc, "據此回答 RQ3。", start=390),
        "據此回答 RQ3。CovWebAgent 六次所選完整執行的平均行覆蓋率為 "
        "51.95%，在目前協定下與公開文獻中的方法相比具有競爭力。"
        "考量雙方統計單位、原始碼版本與插樁範圍並不完全相同，且本文"
        "每個應用只選用一次執行，本研究不宣稱統計上的全面優越性。",
    )
    set_lead(
        find_prefix(doc, "內部效度。", start=390),
        "內部效度。",
        "LLM 非決定性與配額耗盡可能混淆歸因；本文逐次記錄模型與"
        "配額狀態。RQ3 主結果目前每個應用只有一次量測，不能估計"
        "執行間變異，因此只報告原始終值、執行來源與限制，不以小幅"
        "差異作統計推論。",
    )
    set_lead(
        find_prefix(doc, "比較可重現性。", start=390),
        "比較可重現性。",
        "部分既有方法未提供足以在同一環境完整重跑的程式碼與設定，"
        "因此本文只能引用公開文獻數值。不同原始碼版本、插樁範圍與"
        "執行環境都可能影響絕對覆蓋率。主結果為一小時所選完整單次"
        "執行，並以結果 manifest 保存實際路徑與量測口徑；後續仍須"
        "以相同版本與設定組補足重複實驗。",
    )
    set_lead(
        find_prefix(doc, "主要發現。", start=400),
        "主要發現。",
        "CovWebAgent 六筆所選完整單次執行的平均行覆蓋率為 51.95%。"
        "兩個 LLM 輔助模組在 Parabank 各自帶來明顯增益，但同時啟用"
        "沒有加成。由於主結果與部分消融皆為單次量測，且 Gadael 與 "
        "4gaBoards 的量測範圍受限，本文將結論限定為目前資料支持的"
        "效果大小與趨勢。",
    )
    appendix_b = find_prefix(doc, "附錄 B.", start=420)
    set_text(appendix_b, "附錄 B. 論文概念與程式碼錨點")
    appendix_b.runs[0].bold = True
    set_text(
        find_prefix(doc, "（輸出受限為", start=440),
        "（輸出最多包含三個 boost_urls、兩個 boost_families 與兩個 "
        "deprioritize_families；候選集封閉且不得捏造 URL；見 §3.4.1。）",
    )


def set_document_fonts(doc: Document) -> None:
    """Use BiauKai for CJK and Times New Roman for Latin throughout Word."""

    def set_rfonts(rpr) -> None:
        fonts = rpr.find(qn("w:rFonts"))
        if fonts is None:
            fonts = OxmlElement("w:rFonts")
            rpr.insert(0, fonts)
        for attr in ("ascii", "hAnsi", "cs"):
            fonts.set(qn(f"w:{attr}"), "Times New Roman")
        fonts.set(qn("w:eastAsia"), "標楷體")
        for attr in ("asciiTheme", "hAnsiTheme", "eastAsiaTheme", "cstheme"):
            fonts.attrib.pop(qn(f"w:{attr}"), None)

    styles = doc.styles.element
    defaults = styles.find(qn("w:docDefaults"))
    if defaults is None:
        defaults = OxmlElement("w:docDefaults")
        styles.insert(0, defaults)
    rpr_default = defaults.find(qn("w:rPrDefault"))
    if rpr_default is None:
        rpr_default = OxmlElement("w:rPrDefault")
        defaults.append(rpr_default)
    rpr = rpr_default.find(qn("w:rPr"))
    if rpr is None:
        rpr = OxmlElement("w:rPr")
        rpr_default.append(rpr)
    set_rfonts(rpr)

    for style in doc.styles:
        rpr = style.element.get_or_add_rPr()
        set_rfonts(rpr)

    containers = [doc]
    for section in doc.sections:
        containers.extend([section.header, section.footer])
        containers.extend(
            [
                section.first_page_header,
                section.first_page_footer,
                section.even_page_header,
                section.even_page_footer,
            ]
        )
    for container in containers:
        for paragraph in container.paragraphs:
            for run in paragraph.runs:
                run.font.name = "Times New Roman"
                set_rfonts(run._r.get_or_add_rPr())
        for table in container.tables:
            for row in table.rows:
                for cell in row.cells:
                    for paragraph in cell.paragraphs:
                        for run in paragraph.runs:
                            run.font.name = "Times New Roman"
                            set_rfonts(run._r.get_or_add_rPr())


def main() -> None:
    doc = Document(SOURCE)

    # Capture structural paragraphs before any removals shift the public list.
    hr_paragraphs = [
        p
        for p in doc.paragraphs
        if p._p.xpath(
            ".//*[@*[local-name()='hr']='t']"
        )
    ]
    empty_indices = [
        32,
        34,
        35,
        36,
        94,
        95,
        116,
        138,
        168,
        250,
        251,
        252,
        253,
        376,
        398,
        399,
        405,
    ]
    empty_paragraphs = [doc.paragraphs[i] for i in empty_indices]
    duplicate_abstract = doc.paragraphs[33]

    # 9. Make the Chinese and English abstracts exact conceptual translations.
    set_text(
        find_prefix(doc, "在現代 Web 應用的自動化 GUI 測試中"),
        "現代 Web 應用自動化 GUI 測試的核心挑戰，不只是造訪多少頁面，而是"
        "能否完成具有前置條件的多步工作流。本文提出 CovWebAgent，以規則式"
        "執行器為主，並以結構化頁面觀察、Web 狀態圖、任務規劃樹與資源池保存"
        "跨頁面狀態。所選主設定只在探索停滯或記憶累積足夠新證據時，使用 LLM "
        "進行有界的探索優先序調整；覆蓋率導向任務規劃另作為消融因子評估。"
        "跨表單識別碼重用、行內編輯、表單優先探索"
        "與送出前完整性檢查，則用於提高深層伺服器邏輯的可達性。實驗涵蓋六個"
        "開源受測應用，採一小時預算、固定覆蓋率分母，並為每個應用選用一次可"
        "追溯的完整執行；Gadael 使用近期細部設定中伺服器端行覆蓋率最高的完整"
        "執行。六個應用的平均行覆蓋率為 51.95%。結果與公開文獻中的方法相比"
        "具有競爭力，但主結果為單次執行（n=1），且量測範圍不完全相同，因此"
        "不據此宣稱統計上的優越性。消融結果顯示，LLM 輔助模組的增益主要集中"
        "於 Parabank，兩者同時啟用並未產生加成；跨應用最明顯的覆蓋來源仍是"
        "規則式的深層表單處理機制。",
    )
    set_text(
        find_prefix(doc, "A major obstacle to code coverage"),
        "The central challenge in automated GUI testing of modern web applications is "
        "not merely how many pages are visited, but whether multi-step workflows with "
        "prerequisites can be completed. This thesis presents CovWebAgent, which uses a "
        "rule-based executor and preserves cross-page state through structured page "
        "observations, a web-state graph, a task-planning tree, and a resource pool. The "
        "selected primary configuration uses an LLM only for bounded exploration "
        "reprioritization when exploration stagnates or memory accumulates sufficient "
        "new evidence; coverage-guided task planning is evaluated separately as an "
        "ablation factor. Cross-"
        "form identifier reuse, inline editing, form-focused exploration, and pre-"
        "submission completeness checks improve access to deep server-side logic. The "
        "evaluation covers six open-source applications under a one-hour budget with "
        "fixed coverage denominators and one traceable completed run selected for each "
        "application; for Gadael, the selected run is the completed recent fine-setting "
        "run with the highest server-side line coverage. The mean line coverage across "
        "the six applications is 51.95%. The results are competitive with methods "
        "reported in the literature, but the primary results are single runs (n=1) and "
        "the measurement scopes are not fully identical; therefore, no claim of "
        "statistical superiority is made. Ablation results show that the gains from the "
        "LLM-assisted modules are concentrated in Parabank and are not additive when "
        "both modules are enabled. Across applications, the clearest coverage gains "
        "still come from the rule-based mechanisms for deep form handling.",
    )

    # 2. Reframe TEMAC as one representative related method.
    text_updates = [
        ("2.2 TEMAC 與我們的差異", "2.2 既有覆蓋率導向方法與本文定位"),
        (
            "表 2.1 CovWebAgent vs. TEMAC",
            "表 2.1  代表性覆蓋率導向方法與本文設計對照",
        ),
        (
            "圖 2.1 CovWebAgent 與 TEMAC 方法對照",
            "圖 2.1  代表性探索流程與本文方法定位",
        ),
        (
            "我們以 TEMAC 為主要比較對象",
            "近期覆蓋率導向方法常將廣泛探索與停滯後的深度任務分成不同階段；"
            "TEMAC [5] 是其中一個代表例。本文沿用相關研究採用的受測應用集合，"
            "是為了延續評測對象與方便讀者理解數值範圍，而不是針對單一系統設計。"
            "表 2.1 用一般化的設計面向說明本文定位。",
        ),
        (
            "TEMAC 為兩階段多代理架構",
            "圖左概括代表性的兩階段流程：先廣泛探索，停滯後再根據已蒐集證據"
            "產生深層任務；圖右則呈現 CovWebAgent 的單一規則式主迴圈。本文的 "
            "LLM 僅在明確條件成立時進行有界規劃或優先序調整，執行權仍由規則式"
            "驅動器掌握。",
        ),
        (
            "因此，本文的研究框定不是",
            "因此，本文關注的是如何在固定預算內，把一般探索與少量深度規劃"
            "安排在適合的時機，並持續推進具有前置條件的工作流。",
        ),
    ]
    for prefix, replacement in text_updates:
        matches = [
            p
            for p in doc.paragraphs
            if normalize(p.text).startswith(normalize(prefix))
        ]
        if not matches:
            raise RuntimeError(f"missing paragraph prefix: {prefix!r}")
        for paragraph in matches:
            set_text(paragraph, replacement)

    set_text(
        find_prefix(doc, "LLM 代理透過推理下一步該做什麼"),
        "近期 LLM 網頁代理以語義推理補足一般爬蟲缺乏任務概念的限制。部分方法"
        "在廣泛探索後，依停滯或覆蓋率訊號摘要已知狀態、推斷待測功能，再交由"
        "規劃與執行模組處理。這些方法顯示 LLM 有助於深層任務，但在異質受測"
        "應用中仍會遇到三類常見問題：",
    )
    set_text(
        find_prefix(doc, "本論文共分為六章"),
        "本論文共分為六章。第一章說明研究背景、動機、貢獻與組織架構；第二章"
        "回顧覆蓋率導向 Web 探索、代表性既有方法及共通失效型態；第三章介紹 "
        "CovWebAgent；第四章說明系統實作；第五章呈現實驗設計、結果與效度威脅；"
        "第六章總結貢獻與未來工作。",
    )
    set_text(
        find_prefix(doc, "傳統爬蟲以最大化狀態發現為目標"),
        "傳統爬蟲以最大化狀態發現為目標：Crawljax 由 DOM 變異建立狀態流圖，"
        "後續工作加入片段、模型或強化學習導引。近期覆蓋率導向方法則進一步"
        "使用已發現的頁面、轉移與量測訊號產生較高層次任務，並將任務規劃與"
        "執行分工。",
    )
    set_text(
        find_prefix(doc, "本節依方法取向"),
        "本節依方法取向，先回顧網頁狀態探索，再討論強化學習與 LLM 代理，"
        "最後說明本文與既有方法的差異。引用以同儕審查的期刊或會議論文為主；"
        "WebRLED [4]、TEMAC [5] 與 UI-TARS [6] 目前僅有可查得的預印本版本，"
        "因與本文研究脈絡相關而保留，並在參考文獻中明確標示為 arXiv 預印本。",
    )
    set_text(
        find_prefix(doc, "Liu 等人 [5] 提出 TEMAC"),
        "Liu 等人 [5] 提出 TEMAC，以多代理協作進行自動化網頁 GUI 測試。該"
        "方法先廣泛探索應用狀態，覆蓋率停滯後再摘要已蒐集資訊、推斷尚未覆蓋"
        "的功能，並由規劃與執行代理處理深層任務。本文將其視為近期覆蓋率導向"
        "方法的一個代表，用來說明兩階段設計與本文單一規則式主迴圈的差異。",
    )
    set_text(
        find_prefix(doc, "Qin 等人 [6] 提出 UI-TARS"),
        "Qin 等人 [6] 提出 UI-TARS，以端到端方式將 GUI 觀察映射為操作，著重"
        "視覺接地能力。它可作為其他代理系統的執行元件；本文則使用結構化觀察"
        "與元件接地，兩者代表不同的介面操作取向。",
    )
    set_text(
        find_prefix(doc, "Fan 等人 [11] 探討"),
        "Fan 等人 [11] 探討合作式多代理強化學習，透過代理分工與協調擴大狀態"
        "探索效率；其方法仍屬強化學習範式，未引入本文所使用的顯式工作流與"
        "資源依賴推理。",
    )

    # Neutral conceptual method figure; keep the current CovWebAgent panel.
    replace_inline_image(
        doc, "/word/media/image5.png", GENERIC_METHOD, width_inches=3.08
    )

    # 4. Keep only mechanisms evidenced by the selected runs in the main
    # chapter.  Inconsistent, disabled, or negative exploratory mechanisms are
    # summarized in Appendix A instead of being presented as the core method.
    set_text(
        find_prefix(doc, "資源池（Resource Pool） 是具區辨性的記憶"),
        "資源池（Resource Pool）是一組帶有型別、值與狀態的資源記錄。觀察與"
        "操作會被分類為資源的生產者或使用者，使工作流前置條件可以被明確檢查。"
        "目前主結果使用兩個層次：跨表單真實識別值的擷取與重用，以及資料建立"
        "或更新後重新造訪原先受阻的頁面。預設未啟用的探索性功能僅在附錄 A "
        "簡要列出，不納入主要方法的效果歸因。",
    )
    for paragraph in [
        p
        for p in doc.paragraphs
        if normalize(p.text).startswith("表 3.1 資源運用的三個層次")
    ]:
        set_text(paragraph, "表 3.1　資源運用的主要層次與其運作狀態")
    for paragraph in [
        p for p in doc.paragraphs if normalize(p.text).startswith("附錄 A.")
    ]:
        set_text(paragraph, "附錄 A. 主實驗設定與探索性功能")
    appendix_intro = find_prefix(doc, "（aligned-planning")
    set_text(
        appendix_intro,
        "RQ3 的六次所選主執行皆屬 online-attention 系列；role-value、"
        "aligned-planning 與 full-llm 僅用於消融比較。整批 LLM 欄位填值"
        "與未知欄位分類只在 TimeOff 與 Gadael 開啟，其餘四次關閉，且目前"
        "沒有獨立消融證明穩定正效益，因此不列為核心方法。條件式欄位值救援"
        "另依送出失敗觸發，與整批填值分開記錄。其他在六次主執行中關閉，或"
        "只有探索性與負面證據的功能，均列於本附錄，不納入主要結果歸因。",
    )
    appendix_table = doc.tables[13]
    appendix_table._tbl.addprevious(appendix_intro._p)
    set_cell_text(appendix_table.rows[0].cells[0], "設定組或功能")
    set_cell_text(appendix_table.rows[0].cells[1], "實際狀態與本文處理方式")
    set_cell_text(
        appendix_table.rows[1].cells[1],
        "消融下限。關閉結構化觀察、圖脈絡、待探索頁面優先序、LLM "
        "輔助模組與探查工具。",
    )
    set_cell_text(
        appendix_table.rows[2].cells[1],
        "規則式共同基底。開啟結構化觀察、圖與規劃記憶、待探索頁面"
        "優先序及工作流範本；兩個 LLM 消融因子關閉。",
    )
    set_cell_text(
        appendix_table.rows[3].cells[1],
        "以 role-value 為基礎，另外開啟覆蓋率導向任務規劃、條件式欄位值"
        "救援、工作流觸發、即時微型規劃與有限修復；探索優先序調整關閉。",
    )
    set_cell_text(
        appendix_table.rows[4].cells[1],
        "以 role-value 為基礎，另外開啟條件式欄位值救援與 "
        "ENABLE_ONLINE_ATTENTION_AUDIT；覆蓋率導向任務規劃關閉。",
    )
    set_cell_text(
        appendix_table.rows[5].cells[1],
        "以 role-value 為基礎，同時開啟覆蓋率導向任務規劃與探索優先序調整；"
        "僅用於檢查兩項消融因子的交互作用。",
    )
    appendix_rows = [
        (
            "整批 LLM 欄位填值（LLM_FILL）與未知欄位分類（LLM_CLASSIFY）",
            "廉價規則式預設值皆為關閉。六次主執行中僅 TimeOff 與 Gadael "
            "開啟；兩者分別出現 28 次與 5 次欄位值救援，且沒有獨立消融支持"
            "穩定收益，故不納入核心方法歸因。",
        ),
        (
            "條件式欄位值救援",
            "只在規則式送出失敗後嘗試，並可在整批 LLM 填值關閉時獨立"
            "觸發；不再描述成一般表單填值流程。",
        ),
        (
            "覆蓋率導向任務規劃與 full-llm",
            "六次 RQ3 主執行皆關閉 targeted trigger。aligned-planning 與 "
            "full-llm 只屬 RQ2 消融，且 full-llm 未呈現加成。",
        ),
        (
            "資源依賴鏈、狀態轉移與邏輯 LLM 升級",
            "主設定皆關閉，所選執行的邏輯 LLM 呼叫數均為零，只作"
            "探索性記錄。",
        ),
        (
            "深度探查與獨立恢復工具",
            "Deep Audit、Depth Probe、Verified Probe、Supervisor 與早期"
            "深度稽核在六次主執行中皆關閉。",
        ),
        (
            "負面或舊式功能",
            "寫入飽和條件曾造成覆蓋率下降。ISP、Two Phase、Knowledge "
            "Persistence、CoT Mutations、Delete Commander、LLM Diagnostic、"
            "頁面群組 LLM 審查及預先植入頁面亦皆關閉。",
        ),
    ]
    for module, status in appendix_rows:
        row = appendix_table.add_row()
        set_cell_text(row.cells[0], module)
        set_cell_text(row.cells[1], status)
    for row in appendix_table.rows:
        set_row_font_size(row, 9.0)
        tr_pr = row._tr.get_or_add_trPr()
        if tr_pr.find(qn("w:cantSplit")) is None:
            tr_pr.append(OxmlElement("w:cantSplit"))

    # Remove disabled tools from the core-method narrative.
    set_text(
        find_prefix(doc, "此外，兩個可消融的工具驗證並恢復可疑狀態"),
        "未納入六次所選主執行的探索性工具，僅於附錄 A 保留簡短設定與"
        "結果，不屬於本文的核心執行路徑。",
    )
    set_text(
        find_prefix(doc, "工作流感知探索包含兩個層次。"),
        "所選主設定先以規則式廣度優先搜尋處理大部分低成本探索，再於探索"
        "停滯或記憶累積足夠新證據時，啟用 LLM 導引的探索優先序調整。"
        "模型只重新排列既有候選，不直接執行瀏覽器動作。",
    )
    set_text(
        find_prefix(doc, "系統先計算工作流機會分數。"),
        "候選集合完全取自 Sitemap、PlanTree、目前可見連結與工作流記憶；"
        "模型不得新增集合外的網址或動作。",
    )
    set_text(
        find_prefix(doc, "規劃器發出意圖；"),
        "規則式決策器依調整後的分數選擇動作，再由結構化觀察器將動作"
        "接地到目前頁面中允許操作的元件。",
    )
    set_text(
        find_prefix(doc, "因為「點擊開啟表單」會改變 UI"),
        "覆蓋率導向任務規劃不屬於六次 RQ3 所選主執行；其觸發條件與有限"
        "修復只作為 RQ2 消融因子，設定細節移至附錄 A。",
    )
    set_text(
        find_prefix(doc, "探索優先序調整由 ENABLE_ONLINE_ATTENTION_AUDIT 啟用。"),
        "探索優先序調整由 ENABLE_ONLINE_ATTENTION_AUDIT 啟用。六次所選"
        "主執行皆開啟此功能，並關閉覆蓋率導向任務規劃。每次觸發原因、"
        "候選集合、模型輸出及分數變化都記錄於 "
        "logs/online_attention_audit_history.json，供事後追蹤。",
    )

    # Rule-first form handling is the common implementation.  Blanket LLM fill
    # is inconsistent across selected runs and therefore belongs in Appendix A.
    set_text(
        find_prefix(doc, "跨表單識別碼重用由 strategies/form_ops.py 實作。"),
        "跨表單識別碼重用由 strategies/form_ops.py 實作。"
        "_harvest_real_ids_from_page 從 URL、連結、表單 action 與 select "
        "選項擷取候選值；_is_real_resource_id 排除含空白或不符合識別碼"
        "形式的文字；_identity_role_key 將欄位正規化為可比較的角色鍵。"
        "有效值寫入每次執行獨立的資源池，後續表單優先取用同角色的實際值，"
        "找不到時才使用受限制的合成資料。每次擷取來源、角色鍵與使用位置"
        "均寫入 resource_id_pool.json，避免不同執行互相污染。",
    )
    set_text(
        find_prefix(doc, "表單處理採兩層策略。"),
        "主實驗的共同表單流程採規則優先策略。系統依欄位名稱、標籤、型別、"
        "已知語義角色與資源池選值；送出前掃描可見空欄，並同步確認欄位。"
        "送出後再以網址或 ui_hash 改變、成功或驗證訊息及實際寫入請求共同"
        "判定結果，失敗時依明確驗證訊息進行有限次規則式修正。整批 LLM 欄位"
        "填值與未知欄位分類不是六次所選執行的一致設定，故移至附錄 A。",
    )
    replace_inline_image(
        doc, "/word/media/image23.png", RULE_FIRST_FORM, width_inches=4.15
    )
    set_caption(
        find_prefix(doc, "圖 4.5", start=330),
        "圖 4.5　規則優先的表單填值、送出與結果驗證流程",
    )
    for index, paragraph in enumerate(doc.paragraphs):
        if normalize(paragraph.text).startswith("圖 4.5"):
            if index >= 300:
                set_caption(
                    paragraph,
                    "圖 4.5　規則優先的表單填值、送出與結果驗證流程",
                )
            else:
                set_text(
                    paragraph,
                    "圖 4.5　規則優先的表單填值、送出與結果驗證流程",
                )
    set_text(
        find_prefix(doc, "規則式填值處理一般欄位"),
        "規則式填值優先使用已驗證的實際識別碼與受限制的合成資料；送出前"
        "完整性檢查補齊可見空欄並同步確認欄位。對下拉選單、日期選擇器與"
        "框架化元件，多步操作由 browser_drivers.py 的 "
        "execute_interaction_steps 執行，成功步驟存入 "
        "ComponentInteractionMemory。元件狀態必須在操作後產生可觀察變化"
        "才記為成功；失敗步驟會記錄並限制重試次數。圖 4.5 與圖 4.6 "
        "分別呈現規則優先的表單流程及非文字元件處理流程。",
    )
    remove_table_row(doc.tables[3], 3)
    for row_index in (13, 12, 8, 7):
        remove_table_row(doc.tables[8], row_index)
    set_text(
        find_prefix(doc, "消融 B 以 online-attention"),
        "消融 B 以 online-attention 為參考設定組，每次只移除一個經 VERIFY "
        "確認生效的旗標。若差異小於同一應用的執行間變異，只記錄為未觀察到"
        "明確效果。",
    )
    set_text(
        find_prefix(doc, "B9 至 B12"),
        "B9 至 B11 與資源重用及規劃主張直接相關，優先在 Parabank 與 "
        "Agilefant 執行。B11 對應 role-value 與 online-attention 的比較；"
        "只有最後生效旗標已由 VERIFY 記錄檔確認時，才可與消融 A 共用資料。",
    )

    # 5/6. Replace opaque and region-specific terminology in key prose.
    set_text(
        find_prefix(doc, "• 探索陷入局部迴圈"),
        "• 探索陷入局部迴圈（local exploration loop）。代理可能反覆造訪相近"
        "頁面而沒有新增覆蓋；例如在同一資料物件的編輯、詳細資料與排程頁面間"
        "循環，或把彈出視窗、空白畫面及僅顯示介面外框的畫面誤判為進展。",
    )
    set_text(
        find_prefix(doc, "Modal／殼層感知"),
        "空白與載入中畫面辨識。只有彈出視窗、載入指示畫面、空白畫面，或僅"
        "顯示介面外框而沒有實質內容的畫面，不計為工作流推進。",
    )

    # 8. Regenerate and replace the traceable selected-run curve and current
    # architecture figure.
    replace_inline_image(
        doc, "/word/media/image8.png", ARCHITECTURE, width_inches=6.5
    )
    replace_inline_image(
        doc, "/word/media/image25.png", COVERAGE_CURVE, width_inches=6.55
    )
    curve_entries = [
        p
        for p in doc.paragraphs
        if normalize(p.text).startswith("圖 5.1 六個 AUT")
    ]
    if len(curve_entries) != 2:
        raise RuntimeError(f"expected 2 Figure 5.1 entries, got {len(curve_entries)}")
    set_text(
        curve_entries[0],
        "圖 5.1  各 AUT 行覆蓋率–時間曲線（所選單次執行）",
    )
    set_caption(
        find_prefix(doc, "圖 5.1 六個 AUT", start=350),
        "圖 5.1　各 AUT 行覆蓋率–時間曲線（所選單次執行；Gadael 星號為"
        "同一執行的 server-source-only 主表終值）",
    )
    set_text(
        find_prefix(doc, "圖 5.1 由六筆所選 run"),
        "圖 5.1 由六次所選執行的 coverage_history.json 重新產生，保留實際"
        "檢查點而不補造缺少的區段。Gadael 曲線使用同一執行的完整應用歷程，"
        "終值為 45.81%；主表採 coverage.json 的 server-source-only 終值 "
        "45.34%，因未保存該口徑的逐時檢查點，圖中只以星號標出終值。兩種口徑"
        "不混算，曲線也不代表多次執行的平均趨勢。",
    )
    remove_paragraph(find_prefix(doc, "曲線保留各 coverage history"))

    # 2/8. Neutralize RQ3 comparison language without removing the published
    # TEMAC column from the literature table.
    neutral_updates = [
        (
            "RQ3（整體有效性） CovWebAgent 於最終覆蓋率上",
            "RQ3（整體有效性） 與既有自動 Web 探索方法相比，CovWebAgent 的"
            "最終覆蓋率與覆蓋率–時間表現如何？",
        ),
        (
            "RQ3（整體有效性）。 CovWebAgent 的工作流感知探索",
            "RQ3（整體有效性）。與既有自動 Web 探索方法相比，CovWebAgent 的"
            "最終覆蓋率與覆蓋率–時間表現如何？",
        ),
        (
            "我們沿用既有研究（TEMAC）評測採用的六個開源 AUT",
            "本文選用既有自動網頁測試研究常見的六個開源 AUT：Realworld、"
            "4gaBoards、TimeOff、Gadael、Parabank 與 Agilefant。它們涵蓋多"
            "角色、表單密集、多步工作流，以及彈出視窗、空白畫面或僅顯示介面"
            "外框的情形。NodeBB 僅用於內部機制開發，不納入論文平均。",
        ),
        (
            "上述受測應用之選取基於三項考量",
            "受測應用的選取考量包括：延續公開文獻的評測對象、涵蓋不同領域與"
            "失效型態，以及可自行部署並進行插樁量測。六個應用分布於部落格、"
            "協作、請假管理、金融與專案管理等領域，且具有真實的伺服器端邏輯，"
            "適合檢查策略是否能跨不同應用使用。合成或玩具型應用不納入本研究。",
        ),
        (
            "主度量為固定分母下的行覆蓋率",
            "主度量為固定分母下的行覆蓋率、分支覆蓋率及覆蓋率隨時間變化。"
            "本文為每個 AUT 報告一次所選的一小時完整執行（n=1）；既有方法欄位"
            "則採公開文獻報告值，統計單位可能不同。比較時要求相同應用版本、"
            "插樁範圍與固定分母；server-source-only 與 whole-app 不直接比較；"
            "每次執行保存設定組、最後生效旗標、模型、配額、登入初始化與覆蓋率"
            "檢查點。n=1 不估計執行間變異，也不以小幅差異宣稱優越性。",
        ),
        (
            "為與 TEMAC 的四個 GPT-4o 規劃代理公平比較",
            "主要實驗使用 GPT-4o，以對齊公開文獻中常見的 LLM 設定；gpt-4o-mini"
            "僅用於低成本功能確認。CovWebAgent 以結構化觀察器與元件接地執行"
            "動作，和視覺式端到端執行方式不同，因此本文只比較公開結果，不宣稱"
            "完整重現其他方法的實作環境。",
        ),
        (
            "TEMAC 為主要參考基線",
            "表 5.3 的既有方法數值取自原始論文，本文未在完全相同的硬體、版本"
            "與插樁環境中重跑，因此這些數值屬跨研究的描述性比較，不是完全受控"
            "的直接實驗。",
        ),
        (
            "整體結果。六個所選完整單次執行",
            "整體結果。六個所選完整單次執行的平均行覆蓋率為 51.95%。在六個"
            "應用中，有五個達到或高於表中相對應的最高公開參考值；Gadael 較低，"
            "且其主結果僅計算伺服器端原始碼。由於本文為 n=1、公開文獻多採重複"
            "執行彙整，量測範圍也不完全一致，這項比較只用於描述數值位置，不"
            "作統計上的優越性主張。",
        ),
        (
            "據此回答 RQ3",
            "據此回答 RQ3。CovWebAgent 六次所選完整執行的平均行覆蓋率為 "
            "51.95%，在目前協定下與公開文獻中的方法相比具有競爭力。考量雙方"
            "統計單位、原始碼版本與插樁範圍並不完全相同，且本文主結果為 n=1，"
            "本研究不宣稱統計上的全面優越性。",
        ),
        (
            "比較可重現性。TEMAC 未公開程式碼",
            "比較可重現性。部分既有方法未提供足以在同一環境完整重跑的程式碼"
            "與設定，因此本文只能引用公開文獻數值。不同原始碼版本、插樁範圍"
            "與執行環境都可能影響絕對覆蓋率；Gadael 的 server-source-only 與 "
            "4gaBoards 的較低可比性量測亦構成限制。主結果為一小時、所選完整"
            "單次執行（n=1），並以結果 manifest 保存實際路徑與量測口徑；後續"
            "仍須以相同版本與設定組補足重複實驗。",
        ),
        (
            "後期覆蓋率受應用結構限制",
            "後期覆蓋率受應用結構限制。部分應用的目前數值高於公開文獻參考值，"
            "但 Gadael 只量測伺服器端原始碼，不能視為完全等價的絕對比較。整體"
            "結果顯示，完成深層表單與資源前置流程，通常比增加 LLM 呼叫次數更"
            "直接影響覆蓋率。",
        ),
    ]
    for prefix, replacement in neutral_updates:
        set_text(find_prefix(doc, prefix), replacement)

    table_53_entries = [
        p
        for p in doc.paragraphs
        if normalize(p.text).startswith("表 5.3 RQ3 主結果")
    ]
    if len(table_53_entries) != 2:
        raise RuntimeError(
            f"expected 2 Table 5.3 entries, got {len(table_53_entries)}"
        )
    set_text(table_53_entries[0], "表 5.3  RQ3 主結果：各 AUT 行覆蓋率")
    set_table_caption(
        table_53_entries[1],
        "表 5.3　RQ3 主結果：各 AUT 行覆蓋率（%）。既有方法數值取自公開"
        "文獻；CovWebAgent 為所選完整單次執行（n=1；Gadael 為近期細部"
        "設定中最高的 server-source-only 完整結果）",
    )

    # Table 2.1 becomes a neutral design comparison.
    table = doc.tables[0]
    set_cell_text(table.cell(0, 1), "代表性兩階段 LLM 方法")
    set_cell_text(table.cell(2, 2), "動態機會分數＋工作流觸發條件")
    set_cell_text(
        table.cell(4, 2),
        "覆蓋率導向規劃器＋結構化觀察器元件接地＋動態微修復",
    )

    # Plain-language replacements in the failure and limitation tables.
    set_cell_text(
        doc.tables[1].cell(2, 0),
        "無工作流進展的空白或載入中畫面（彈出視窗／載入指示畫面／"
        "僅顯示介面外框）",
    )
    set_cell_text(doc.tables[1].cell(2, 1), "空白與載入中畫面辨識")
    set_cell_text(
        doc.tables[11].cell(3, 3),
        "空白、僅顯示介面外框或彈出視窗的畫面，以及自訂介面元件"
        "（如 react-select）(ii)",
    )
    set_cell_text(
        doc.tables[11].cell(6, 3),
        "管理員限制、自訂介面元件與行內編輯元件 (i, ii)",
    )

    # Headings/captions and remaining terminology.
    visible_updates = [
        ("4.1 系統架構與技術棧", "4.1 系統架構與實作環境"),
        ("圖 4.1 系統技術棧與四層實作", "圖 4.1　系統實作環境與主要資料流程"),
        ("表 3.1 資源運用的三個層次", "表 3.1  資源運用的主要層次與其運作狀態"),
        ("圖 3.1 CovWebAgent 現行整體架構與覆蓋率回饋閉環", "圖 3.1  CovWebAgent 現行整體架構與覆蓋率回饋循環"),
        ("附錄 C. LLM Prompt 清單", "附錄 C. LLM 提示詞清單"),
    ]
    for prefix, replacement in visible_updates:
        matches = [p for p in doc.paragraphs if normalize(p.text).startswith(normalize(prefix))]
        for paragraph in matches:
            set_text(paragraph, replacement)

    replace_visible_text(doc)
    replace_prose_operators(doc)

    # Keep the item title bold, but restore its explanatory sentence to the
    # normal body weight.  The source document accidentally bolded the entire
    # paragraph.
    set_lead(
        find_prefix(doc, "頁面群組層級低收益降權。", start=280),
        "頁面群組層級低收益降權。",
        " 某頁面群組被反覆造訪卻無新覆蓋時，降低整個頁面群組的優先序，"
        "而非僅降低單一 URL。",
    )

    # 1/3. Remove divider shapes, the duplicate abstract, and genuinely empty
    # spacer paragraphs while preserving cover layout, page breaks, pictures,
    # and section breaks.
    for paragraph in hr_paragraphs:
        remove_paragraph(paragraph)
    remove_paragraph(duplicate_abstract)
    for paragraph in empty_paragraphs:
        remove_paragraph(paragraph)
    for paragraph in doc.paragraphs:
        if paragraph._p.xpath(".//w:drawing") and paragraph._p.xpath(".//w:br"):
            for br in paragraph._p.xpath(".//w:br"):
                br.getparent().remove(br)
    # Remove the accidental leading line break before the English cover title.
    cover_title = doc.paragraphs[9]
    for run in cover_title.runs:
        if run.text:
            run.text = run.text.lstrip("\r\n")
            break

    # 7. Word-facing exact font names; generated raster assets use local
    # Kai-style and Times-compatible rendering fallbacks.
    set_document_fonts(doc)
    set_update_fields(doc)
    doc.save(TARGET)

    print(f"saved: {TARGET}")
    print(f"removed_dividers={len(hr_paragraphs)}")
    print(f"removed_empty_spacers={len(empty_paragraphs)}")


if __name__ == "__main__":
    main()
