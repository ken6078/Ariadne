from __future__ import annotations

from copy import deepcopy
from pathlib import Path
import shutil

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn


DOCX = Path(__file__).with_name(
    "覆蓋率導向之_LLM_代理人於網頁應用程式探索之研究_final.docx"
)
BACKUP = DOCX.with_name(DOCX.stem + "_修改前備份_20260727.docx")


def set_text(paragraph, text: str) -> None:
    if paragraph.runs:
        paragraph.runs[0].text = text
        for run in paragraph.runs[1:]:
            run.text = ""
    else:
        paragraph.add_run(text)


def replace_prefix(doc: Document, prefix: str, text: str) -> None:
    matches = [p for p in doc.paragraphs if p.text.startswith(prefix)]
    if len(matches) != 1:
        raise RuntimeError(f"Expected one paragraph starting with {prefix!r}, got {len(matches)}")
    set_text(matches[0], text)


def insert_after(paragraph, text: str, style: str | None = None):
    new_p = OxmlElement("w:p")
    if paragraph._p.pPr is not None:
        new_p.append(deepcopy(paragraph._p.pPr))
    paragraph._p.addnext(new_p)
    from docx.text.paragraph import Paragraph

    result = Paragraph(new_p, paragraph._parent)
    if style:
        result.style = style
    run = result.add_run(text)
    run._r.get_or_add_rPr()
    return result


def all_paragraphs(doc: Document):
    yield from doc.paragraphs
    for table in doc.tables:
        for row in table.rows:
            for cell in row.cells:
                yield from cell.paragraphs


def replace_all(doc: Document, old: str, new: str) -> int:
    count = 0
    for paragraph in all_paragraphs(doc):
        if old in paragraph.text:
            set_text(paragraph, paragraph.text.replace(old, new))
            count += 1
    return count


def main() -> None:
    if not BACKUP.exists():
        shutil.copy2(DOCX, BACKUP)

    doc = Document(DOCX)

    # 摘要先交代問題、方法、實驗與結論，採由上而下的敘事。
    replace_prefix(
        doc,
        "在現代 Web 應用的自動化 GUI 測試中",
        "在現代 Web 應用的自動化 GUI 測試中，程式碼覆蓋率的主要困難不只是造訪頁面數量，而是能否完成具有前置條件的多步工作流，例如建立資料、編輯、送出與驗證。本文提出 CovWebAgent，以規則式探索為主要執行方式，並以結構化頁面觀察、Web 狀態圖、任務規劃樹及資源池維持跨頁面的工作流狀態。當系統偵測到可執行工作流或探索停滯時，才啟用覆蓋率導向任務規劃或 LLM 導引的探索優先序調整；表單處理則透過跨表單識別碼重用、行內編輯、表單優先探索與送出前完整性檢查，提高深層伺服器邏輯的可達性。實驗採六個開源 Web 應用、一小時預算與固定覆蓋率分母。CovWebAgent 的平均行覆蓋率約為 51.9%。在可直接比較的受測應用中，多數結果持平或優於既有方法；Gadael 僅量測伺服器端原始碼，因此不將其絕對數值視為與全應用量測完全等價。消融結果顯示，兩個 LLM 輔助模組的增益主要集中於工作流密集的 Parabank，且同時啟用並無加成；跨應用最明顯的覆蓋率來源則是規則式的深層表單處理機制。",
    )
    replace_prefix(
        doc,
        "A key bottleneck for code coverage in automated GUI testing",
        "A major obstacle to code coverage in automated GUI testing of modern web applications is not merely the number of pages visited, but whether multi-step workflows with prerequisites can be completed. This thesis presents CovWebAgent, a coverage-guided web exploration agent whose primary executor is rule based. The system maintains a structured page observation, a web-state graph, a task-planning tree, and a resource pool to preserve workflow state across pages. Coverage-directed task planning and LLM-guided exploration reprioritization are invoked only when executable workflows or stagnation signals are detected. Cross-form identifier reuse, inline editing, form-focused exploration, and pre-submission completeness checks improve access to deep server-side logic. Experiments use six open-source web applications, a one-hour budget, and fixed coverage denominators. CovWebAgent achieves a mean line coverage of approximately 51.9%. It matches or exceeds prior methods on most directly comparable applications; Gadael is reported with a server-source-only scope and is therefore not treated as fully equivalent to whole-application measurements. Ablation results show that the gains of the two LLM-assisted modules are concentrated in the workflow-heavy Parabank application and are not additive when both modules are enabled. Across applications, the clearest coverage drivers are the rule-based mechanisms for completing deep form workflows.",
    )
    replace_prefix(
        doc,
        "本文提出 CovWebAgent：",
        "本文提出 CovWebAgent，一套以資源依賴關係為核心的工作流感知探索框架。系統由四個層次組成：結構化感知、圖與任務記憶、工作流決策，以及瀏覽器執行與覆蓋率回饋。CovWebAgent 同時維護 Web 狀態圖（Sitemap）、任務規劃樹（PlanTree）與資源池，用以回答目前所在狀態、待完成目標及工作流所需資源。規則式廣度優先搜尋負責一般探索；當頁面具備表單或其他工作流控制項，或覆蓋率長時間沒有增加時，系統才啟用有界的 LLM 規劃或調整待探索頁面的優先序。此設計將 LLM 限定為輔助模組，避免每一步操作都產生推理成本。",
    )

    # 第一、二章：改成較直接的學術用語，並明確交代由問題到方法的關係。
    replace_prefix(
        doc,
        "•　探索塌縮",
        "•　探索陷入局部迴圈（local exploration loop）。代理找到可互動區域後，可能反覆造訪相近頁面而沒有新增覆蓋。例如 TimeOff 會在同一使用者的編輯、詳細資料、排程與缺勤頁面間循環；4gaBoards 可能把彈出視窗或空白殼層誤判為進展；Agilefant 則可能重複編輯同一資料物件。",
    )
    replace_prefix(
        doc,
        "•　工作流前置條件未滿足",
        "•　工作流前置條件未滿足（unmet workflow prerequisites）。若下游功能所需資料尚未建立，操作可能持續失敗。例如 Parabank 的交易流程需要先建立帳戶，再把實際帳戶識別碼填入後續表單。因此，代理必須記錄資源的產生與使用關係，而不是在每個頁面重新猜測輸入值。",
    )
    replace_prefix(
        doc,
        "•　表單接地不完整",
        "•　表單填寫不完整（incomplete form filling）。代理即使到達正確頁面，也可能因欄位辨識或選擇器對應錯誤而漏填必填欄位，導致伺服器拒絕送出。此問題屬於介面操作失敗，而不是探索方向錯誤，因此需要送出前檢查、欄位同步與錯誤後修復。",
    )
    replace_prefix(
        doc,
        "這些並非需要逐一 AUT 修補",
        "上述現象可歸納為三類共通問題：探索陷入局部迴圈、工作流缺少前置資源，以及表單填寫不完整。CovWebAgent 以資源依賴關係連結產生資料的操作與使用資料的操作，再結合 Web 狀態圖及任務規劃樹，決定何時繼續未完成的工作流、何時降低重複頁面的優先序，以及何時啟用較昂貴的 LLM 規劃。",
    )
    replace_prefix(
        doc,
        "研究目的與研究問題。",
        "本研究旨在設計並評估一套覆蓋率導向、工作流感知的 LLM 網頁探索代理 CovWebAgent。整體架構以規則式方法執行大部分操作，只有在明確觸發條件成立時才有限度地使用 LLM。本研究關注此架構能否在固定時間內提高可比較的程式碼覆蓋率，特別是由多步工作流觸發的伺服器端邏輯。研究問題如下：",
    )
    replace_prefix(
        doc,
        "RQ2（模組貢獻）　",
        "RQ2（模組貢獻）　覆蓋率導向任務規劃與 LLM 導引的探索優先序調整，各自能帶來多少覆蓋率增益？兩個模組同時啟用時是否具有加成效果？",
    )
    replace_prefix(
        doc,
        "C1 —",
        "C1：工作流感知的結構化探索框架。CovWebAgent 以結構化觀察器表示頁面及互動元件，並以資源池連結跨頁面、跨表單的資料產生與使用關係。送出前完整性檢查則在一般填值失敗時補齊欄位，使局部 DOM 操作能延伸為可持續執行的工作流（§3.2–§3.4）。",
    )
    replace_prefix(
        doc,
        "C2 —",
        "C2：通用的探索停滯處理策略。系統以頁面群組、同一資料物件的相關頁面、因角色或登入狀態而受阻的頁面，以及未滿足的工作流前置條件作為判斷依據，降低重複探索。這些策略不含特定受測應用的名稱或固定頁面規則（§3.5）；個別策略的覆蓋率貢獻則依第五章消融結果保守解讀。",
    )
    replace_prefix(
        doc,
        "C3 —",
        "C3：具固定分母與量測範圍標記的覆蓋率蒐集流程。系統整合瀏覽器端及伺服器端覆蓋率，記錄各受測應用的插樁範圍，並區分可直接比較、限定範圍比較及內部分析三種結果，降低不同量測方式造成的偏差（§4.2）。",
    )
    replace_prefix(
        doc,
        "策略只吃通用 Web 慣例",
        "策略僅使用通用 Web 結構與行為訊號。例如，欄位名稱或網址參數中的 Id 後綴可表示資源識別碼，頁面群組由路由結構推導，空白畫面或只有載入元件的頁面則由互動結果判定。策略不使用手工建立的領域詞彙表。各受測應用的個別設定僅用於環境建置及覆蓋率插樁，不參與探索決策。",
    )
    replace_prefix(
        doc,
        "相對於上述各方法，CovWebAgent",
        "綜合上述研究，CovWebAgent 的定位可由四個面向說明。第一，探索以規則式廣度優先搜尋為主，LLM 僅在明確條件成立時介入。第二，頁面觀察採用 DOM、可存取角色、文字與選擇器組成的結構化表示。第三，工作流規劃明確記錄資源的產生與使用關係，使跨頁面前置條件可以被檢查。第四，LLM 只負責生成有界任務或調整探索優先序，不直接取代主要執行迴圈。表 2.3 彙整各方法的差異。",
    )

    # 第三章：以總體架構、資料表示、決策流程、例外處理的順序說明。
    replace_prefix(
        doc,
        "CovWebAgent 是一個封閉的",
        "CovWebAgent 採由上而下的四層架構。輸入為受測應用、探索組態、登入憑證及時間預算；輸出為操作軌跡、狀態與任務記憶、覆蓋率時間序列及最終覆蓋率。每一步依序執行感知、決策、瀏覽器操作與結果評估，評估結果再更新下一步的頁面表示、任務狀態與探索優先序。四層責任如下：",
    )
    replace_prefix(
        doc,
        "一個貫穿全系統的設計約束",
        "系統的主要設計限制是避免依賴特定頁面的規則。所有含表單欄位的頁面均由通用表單處理器處理，輸入值來自資源池、歷史成功操作或合成資料產生器。代理重訪相同 UI 狀態時，會先嘗試重用狀態圖中曾成功的操作；若無可用紀錄，才重新產生輸入。送出成功必須由網址、頁面結構、成功訊息或實際寫入請求等可觀察結果判定，而不是只以點擊送出按鈕作為成功依據。",
    )
    replace_prefix(
        doc,
        "預設驅動器是帶族優先",
        "工作流感知探索包含兩個層次。第一層是規則式廣度優先搜尋，依頁面群組與歷史收益排序待探索頁面，負責大部分低成本探索。第二層只在頁面含表單、建立或編輯控制項，或覆蓋率停滯等條件成立時啟用 LLM，執行有界的任務規劃或探索優先序調整。具體流程如下：",
    )
    replace_prefix(
        doc,
        "一個動態機會分數決定",
        "系統先計算工作流機會分數。只有頁面存在表單、建立、編輯或送出等工作流控制項時，才允許開啟有時間及步數限制的覆蓋率導向任務規劃；只有一般導覽連結的頁面仍交由廣度優先搜尋處理。任務範圍限制在目前頁面群組及其父子路由，避免規劃器在不相關區域間跳轉。",
    )
    replace_all(doc, "3.4.1  動態注意力稽核", "3.4.1  LLM 導引的探索優先序調整")
    replace_prefix(
        doc,
        "上述針對式 trigger",
        "覆蓋率導向任務規劃會產生並執行工作流任務；LLM 導引的探索優先序調整則只判斷哪些候選 URL 與頁面群組應優先探索。候選集合完全來自 Sitemap、PlanTree 與目前可見連結，模型不得產生集合外的目標。模型輸出至多包含三個優先 URL、兩個優先頁面群組及兩個降低優先序的頁面群組，之後由規則式驅動器換算為有期限且會衰減的分數。此模組不直接執行瀏覽器動作。",
    )
    replace_prefix(
        doc,
        "稽核是週期性且證據 gated",
        "探索優先序調整不是每一步都執行。觸發條件包括固定時間間隔、累積足量的新狀態或新 URL、連續多步沒有新增覆蓋率，以及近期建立或更新資料。系統另設定最小起始步數與兩次呼叫間隔，以限制 LLM 成本。每次呼叫的輸入、輸出、觸發原因與套用後分數都記錄於執行日誌，供消融分析與錯誤追蹤。",
    )
    replace_all(doc, "3.4.2  狀態變更重放", "3.4.2  狀態變更後重訪與瀏覽器狀態重設")
    replace_all(doc, "3.4.3  輸入多樣性戰役", "3.4.3  多樣化輸入測試")
    replace_prefix(
        doc,
        "當廣度耗盡",
        "當待探索頁面清單已空，且可寫入表單至少成功提交一次後，系統會重訪已成功的表單並依序套用有效值、過大值、零、負值及邊界值。此機制對應輸入空間劃分與邊界值分析，用於觸發一般成功流程未涵蓋的驗證分支。它只作用於已有成功紀錄的表單，因此不會取代工作流前置條件的建立流程。",
    )
    replace_all(doc, "3.4.4　表單提交深度：表單專注與完整性接地", "3.4.4　表單優先探索與送出前完整性檢查")
    replace_all(doc, "3.4.5　非文字控制項之互動學習（Widget Teacher）", "3.4.5　非文字介面元件的互動處理")
    replace_prefix(
        doc,
        "即便前置條件已滿足",
        "下拉選單、日期選擇器及 react-select 等自訂介面元件通常無法只以 page.fill 或單次 click 完成操作。元件互動處理機制會記錄一組可重用的操作步驟，例如展開、定位選項、選取及確認，並以元件狀態是否改變判定操作是否成功。成功步驟依元件種類存入 ComponentInteractionMemory，同類元件可重用；失敗步驟則記錄失敗原因並暫停重試，避免形成重複操作迴圈。實作流程見 §4.5。",
    )

    # 第四章：補足輸入、元件、資料流、失敗處理、輸出與可重現性。
    replace_prefix(
        doc,
        "本章詳細說明 CovWebAgent",
        "本章由上而下說明 CovWebAgent 的工程實作。首先界定執行環境與模組邊界，其次說明單一步驟的資料流，再依序介紹覆蓋率蒐集、組態管理、批次執行，以及資源重用、表單填值與非文字元件操作等關鍵機制。每節同時說明輸入、處理、輸出與失敗時的處置方式，使第三章的方法可以對應到實際程式與日誌。",
    )
    replace_prefix(
        doc,
        "CovWebAgent 以單一主迴圈",
        "系統入口由 run_ablation.sh 或 agent-launcher 設定受測應用、profile、時間預算與覆蓋率端點，再啟動 main.py。main.py 建立 AgentContext、Playwright Chromium、結構化觀察器、Sitemap、PlanTree、ResourcePool 與覆蓋率蒐集器。瀏覽器操作統一經 browser_drivers.py 執行；表單與識別碼處理由 strategies/form_ops.py 負責；覆蓋率則由 agent_framework/line_branch_coverage.py 透過統一介面讀取。LLM 呼叫均採低溫與結構化輸出，解析失敗時不執行模型建議，而是回到規則式策略。",
    )
    p = next(p for p in doc.paragraphs if p.text.startswith("系統入口由 run_ablation.sh"))
    p2 = insert_after(
        p,
        "單一步驟的資料流如下。第一，觀察器從目前頁面擷取 URL、標題、可互動元件、表單欄位、成功或錯誤訊息及 DOM 摘要。第二，系統以 ui_hash 查詢或更新 Sitemap，並把欄位與連結中可辨識的實際識別碼寫入 ResourcePool。第三，決策器依待探索頁面分數、PlanTree 前置條件、歷史失敗次數及目前 profile 選擇規則式動作或有界 LLM 任務。第四，瀏覽器驅動器執行 click、fill、select 或多步元件操作。第五，系統重新觀察頁面，比較操作前後狀態、網路寫入、錯誤訊息與覆蓋率增量，再更新三種記憶。",
    )
    insert_after(
        p2,
        "失敗處理分為三層。元素定位失敗時，系統使用最新觀察重新對應元件；表單送出失敗時，先補齊空欄、同步確認欄位，再依驗證訊息修正；連續無效操作或覆蓋率停滯時，降低相關頁面群組優先序並改選其他候選。每一步均輸出操作類型、目標元件、觸發策略、前後 ui_hash、成功判定、覆蓋率快照與例外資訊。這些紀錄使單次執行可以重播，也能確認消融旗標是否實際生效。",
    )
    replace_prefix(
        doc,
        "覆蓋率可比性被視為",
        "覆蓋率蒐集依序進行原始碼插樁、執行期間累積、前後端資料合併、固定分母計算及量測範圍標記。各步驟如下：",
    )
    replace_prefix(
        doc,
        "瀏覽器＋伺服器合併",
        "瀏覽器端與伺服器端合併：JavaScript 應用以 Istanbul 格式收集；Java 應用由 JaCoCo 轉為相同的行與分支資料介面。Realworld 合併瀏覽器 window.__coverage__ 與後端 Istanbul；Parabank 與 Agilefant 由 JaCoCo adapter 提供固定類別集合；Gadael 目前僅納入伺服器端 Node 原始碼。",
    )
    replace_prefix(
        doc,
        "固定分母插樁",
        "固定分母：探索開始前建立所有納入範圍檔案的零計數資料，執行中只累加命中次數。未執行的檔案仍保留在分母內，避免只回傳已載入檔案而造成覆蓋率虛高。",
    )
    replace_prefix(
        doc,
        "各 AUT 量測框架正規化",
        "格式正規化：各 adapter 最終輸出一致的檔案、行與分支計數。合併前以正規化路徑去重，並檢查分母、來源版本與插樁範圍是否與該受測應用的其他執行一致。",
    )
    replace_prefix(
        doc,
        "可比性層級標註",
        "量測範圍標記：paper-comparable 表示與主要比較協定具有相同應用與量測範圍；server-source-only 表示只涵蓋伺服器端原始碼；internal-only 僅用於機制開發。不同範圍的數值不混合計算，也不直接解讀為方法優劣。",
    )
    replace_prefix(
        doc,
        "為支援可重現的消融",
        "組態採命名 profile 管理。role-value 是規則式共同基底；aligned-planning 只增加覆蓋率導向任務規劃；online-attention 只增加 LLM 導引的探索優先序調整；full-llm 同時啟用兩者；dom-baseline 則關閉結構化與 LLM 輔助機制。run_ablation.sh 先載入 profile 預設值，再套用命令列或明確的消融覆寫，最後把實際旗標寫入日誌。啟動前的 VERIFY 檢查會比對預期值與最後生效值，避免 profile 重新設定環境變數而使消融失效。",
    )
    replace_prefix(
        doc,
        "為在時間預算下跑完大量",
        "agent-launcher 以「受測應用 × profile × 重複次數」建立執行清單，為每次執行配置獨立的埠號、輸出目錄、環境變數與程序群組。啟動後先等待 Docker 健康檢查及覆蓋率端點可用，再開始計時。監控介面顯示步數、目前 URL、行與分支覆蓋率、記憶體及程序狀態；程序異常、端點失聯或記憶體超過限制時，會保存當前日誌並將該次執行標為失敗，而不把不完整結果納入平均。重新開啟監控器時可依 session 與 PID 接回仍在執行的工作。",
    )
    replace_prefix(
        doc,
        "本節補充第三章數個關鍵機制",
        "跨表單識別碼重用由 strategies/form_ops.py 實作。_harvest_real_ids_from_page 從 URL、連結、表單 action 與 select 選項擷取候選值；_is_real_resource_id 排除含空白或不符合識別碼形式的文字；_identity_role_key 將 fromAccountId、payee.account 等欄位正規化為可比較的角色鍵。有效值寫入每次執行獨立的資源池，後續表單先取同角色的實際值，找不到時才使用合成資料或 LLM 欄位分類。每次擷取來源、角色鍵與使用位置均寫入 resource_id_pool.json，避免不同執行互相污染。",
    )
    replace_prefix(
        doc,
        "表單填值之兩層策略",
        "表單處理採兩層策略。第一層依欄位名稱、label、type、已知語義角色與資源池進行規則式填值；送出前掃描可見空欄，並同步 password confirmation 等成對欄位。第二層只處理無法可靠分類的欄位，以單次 LLM 呼叫為整張表單產生結構化欄位和值。執行器僅接受目前觀察中存在的欄位，不允許模型產生選擇器。送出後以網址或 ui_hash 改變、成功或驗證訊息及實際寫入請求共同判定結果；失敗時最多進行有限次修正。",
    )
    replace_prefix(
        doc,
        "規則式恆常填值",
        "規則式填值處理一般欄位，只有未知或複雜欄位才交由 LLM 批次產生。對下拉選單、日期選擇器與框架化元件，多步操作由 browser_drivers.py 的 execute_interaction_steps 執行，成功步驟存入 ComponentInteractionMemory。元件狀態必須在操作後產生可觀察變化才記為成功；失敗步驟會記錄並限制重試次數。圖 4.5 與圖 4.6 分別呈現兩層填值及非文字元件處理流程。",
    )

    # 第五章：統一協定，補充結果解釋並移除超出資料支持的主張。
    replace_prefix(
        doc,
        "為維持嚴謹，本章後續",
        "本章區分主要結果與探索性消融。RQ3 主表只使用一小時預算及三次重複平均；消融表若只有單次量測，會明確標示 n=1，並只用於描述趨勢，不作統計顯著或跨應用泛化的結論。所有數值均來自已保存的覆蓋率日誌，不採單次最高值。",
    )
    replace_prefix(
        doc,
        "透明度：六個 AUT",
        "六個受測應用皆可產生覆蓋率，但量測範圍不完全相同。Realworld、TimeOff、Parabank 與 Agilefant 具有固定且可重複的主要量測範圍；Gadael 僅量測伺服器端原始碼；4gaBoards 的 V8 轉換式量測仍標示為較低可比性。表 5.3 保留所有數值以呈現整體趨勢，但跨方法的強結論以量測範圍一致者為主。",
    )
    replace_prefix(
        doc,
        "初始狀態與資源依賴反推之驗證。",
        "初始資料設定。每次執行只預先建立登入帳號，不預置貼文、專案或交易紀錄。代理若要測試需要既有資料的頁面，必須先完成建立資料的操作，再把實際識別碼帶入後續表單。此設定可以觀察跨表單識別碼重用與工作流續行是否發生，但不能單獨證明預設關閉的資源鏈規劃模組有效；該模組須以 B12 的獨立消融結果評估。",
    )
    replace_prefix(
        doc,
        "主度量：固定分母",
        "主度量為固定分母下的行覆蓋率、分支覆蓋率及覆蓋率隨時間變化。與 TEMAC 對照時採一小時預算及三次重複平均。比較規則包括：（1）同一受測應用須使用相同原始碼版本、插樁範圍與固定分母；（2）server-source-only 與 whole-app 不直接比較；（3）每次執行記錄 profile、最後生效旗標、模型、API 配額、登入初始化與覆蓋率檢查點；（4）若 LLM 模組未實際觸發或因配額失敗，該次結果不能歸因於該模組；（5）消融 n=1 的差異若小於該應用的執行間變異，只描述為雜訊範圍內。",
    )
    replace_prefix(
        doc,
        "實驗以命名 profile 啟動",
        "實驗以 role-value 為共同基底，形成兩因子設計。因子一是覆蓋率導向任務規劃，因子二是 LLM 導引的探索優先序調整。role-value 關閉兩者，aligned-planning 只開啟因子一，online-attention 只開啟因子二，full-llm 同時開啟兩者；dom-baseline 另作為較低功能的參考組。因子效果必須以 role-value 對相應單模組 profile 計算，不能把 aligned-planning 與 online-attention 視為先後累加。",
    )
    replace_prefix(
        doc,
        "role-value → aligned-planning",
        "role-value 與 aligned-planning 的差異用於估計覆蓋率導向任務規劃的淨效果。",
    )
    replace_prefix(
        doc,
        "role-value → online-attention",
        "role-value 與 online-attention 的差異用於估計 LLM 導引探索優先序調整的淨效果。若另以環境變數關閉功能，必須先由 VERIFY 日誌確認覆寫確實生效。",
    )
    replace_prefix(
        doc,
        "aligned-planning／online-attention → full-llm",
        "full-llm 與兩個單模組 profile 的差異，用於判斷兩個 LLM 輔助模組是互補、重疊或互相干擾。full-llm 中兩個模組仍採條件式介入，不加入額外的固定時間階段切換，以維持兩因子設計。",
    )
    replace_prefix(
        doc,
        "更正說明。",
        "因子解讀原則。aligned-planning 與 online-attention 是兩個互斥的單模組組合，不是逐步累加的兩個階段。因此，任何模組貢獻均以共同基底 role-value 為對照，full-llm 只用於檢查交互作用。",
    )
    replace_prefix(
        doc,
        "所有 run 透過 agent-launcher.py",
        "主要比較採一小時預算。每個「受測應用 × profile」原則上重複三次並報告平均值；目前尚未完成三次重複的消融格明確標示 n=1，且不與三次平均混用。30 分鐘執行僅用於診斷或功能確認，不納入 RQ3 主表。",
    )
    replace_prefix(
        doc,
        "在六個 AUT 上各跑五個 profile",
        "消融 A 以 Parabank、Agilefant 與 4gaBoards 的五個 profile 比較兩個 LLM 因子，因為目前這三個應用具有完整的 profile 組合資料。各應用先比較 role-value 與兩個單模組 profile，再以 full-llm 檢查交互作用；dom-baseline 只提供較低功能的參考值。其餘受測應用未完成相同矩陣，因此不在本節宣稱六個應用皆已完成 2×2 消融。",
    )
    replace_prefix(
        doc,
        "執行指令範例：",
        "執行指令範例為 python agent-launcher.py --aut parabank --profile full-llm。每次執行保存最後生效旗標、模型呼叫紀錄、操作軌跡及覆蓋率檢查點。尚未完成的重複次數不得以預定的 90 次執行數代替實際結果。",
    )
    replace_prefix(
        doc,
        "以 online-attention（完整）為基準",
        "消融 B 以 online-attention 為參考 profile，每次只改變一個經 VERIFY 確認生效的旗標。預設關閉的功能則以啟用後相對參考組的變化呈現。若差異小於同一應用的執行間變異，只記錄為未觀察到明確效果。",
    )
    replace_prefix(
        doc,
        "不逐一 AUT 列「一個 fix」",
        "消融 C 以「策略 × 受測應用」檢查泛化，而不是把每個應用的修正視為獨立方法。若移除同一策略後，至少兩個異質應用都出現大於執行間變異的覆蓋率下降，才視為跨應用證據。目前多數格只有 n=1，且差異落在雜訊範圍，因此本節只能報告未觀察到穩定跨應用效果，不能據此宣稱策略已完成泛化驗證。",
    )
    replace_prefix(
        doc,
        "本次於 Parabank／Agilefant／4gaBoards",
        "本次在 Parabank、Agilefant 與 4gaBoards 對五項策略進行單因子移除。各關閉值均以 VERIFY 日誌確認生效。表 5.2 顯示，多數差異的絕對值不超過 1 個百分點；最大差異為移除 page-group-local 策略後 Parabank 約增加 2.1 個百分點，仍小於該應用約 ±4 個百分點的執行間變異。由於每格只有一次量測，結果只能表示目前沒有觀察到穩定的個別策略效果，不能解讀為策略確定有效或無效。另有較大的表單優先探索與行內編輯差異，但目前分別來自 Gadael 與 Agilefant，仍不足以證明同一機制已在至少兩個異質應用重現。",
    )
    replace_prefix(
        doc,
        "表 5.2　消融 C",
        "表 5.2　消融 C：策略移除後相對參考組的行覆蓋率變化（移除後－參考組，百分點）。正值表示移除後覆蓋率增加，負值表示下降。每格 n=1；Parabank 的執行間變異約為 ±4 個百分點，因此表中差異均只作趨勢描述。",
    )
    replace_prefix(
        doc,
        "據此回答 RQ1。",
        "據此回答 RQ1。目前資料尚未支持任何單一導覽策略已在至少兩個異質受測應用上產生穩定覆蓋率增益。較大的差異集中在表單優先探索與行內編輯，但兩者各只有一個應用的明顯結果。因此，本文可主張這些機制值得保留並進一步重複驗證，但不能宣稱已完成跨應用泛化證明。",
    )
    replace_prefix(
        doc,
        "依 §5.6 消融 A",
        "RQ2 先比較兩個 LLM 因子的主效果，再分析規則式模組。LLM 因子以 role-value 為共同對照；規則式模組則以單因子啟用或移除結果判斷。由於部分格只有單次量測，本節報告效果大小與一致性，不使用統計顯著等用語。",
    )
    replace_prefix(
        doc,
        "消融 A/B 結果：",
        "消融 A 顯示，role-value 已取得大部分覆蓋率。在 Parabank，aligned-planning 由 34.7% 提高至 40.4%，增加 5.7 個百分點；online-attention 為 39.5%，增加 4.8 個百分點。這表示兩個 LLM 模組都能把探索導向需要帳戶前置資料的交易工作流。full-llm 為 37.5%，低於兩個單模組結果，推測原因是兩者使用相近的停滯與工作流訊號，重複提高同一批頁面的優先序，因而分散有限的探索步數。Agilefant 與 4gaBoards 的單模組差異都小於 0.5 個百分點，顯示 LLM 模組的收益不是普遍存在，而是集中在資料依賴較明顯的應用。規則式模組中，移除行內編輯後 Agilefant 約下降 9 個百分點；關閉表單優先探索後 Gadael 由 45.5% 降至 36.8%，顯示能否完成實際寫入，比增加一般頁面造訪數更直接影響後端覆蓋率。",
    )
    replace_prefix(
        doc,
        "動態注意力稽核之單因子驗證",
        "探索優先序調整的額外旗標檢查。另一次以環境變數關閉 ENABLE_ONLINE_ATTENTION_AUDIT 的比較，結果未回到 role-value 的覆蓋率水準，與 profile 層的兩因子結果不一致。檢查後發現 profile 可能在較後階段重新設定該旗標，因此無法確認此組覆寫確實生效。本文不把這組數值列為模組效果證據，而以具有最後旗標紀錄的 profile 比較為主。此問題也促使第 4.3 節加入啟動前後的旗標驗證。",
    )
    replace_prefix(
        doc,
        "表單專注（form-focus）消融",
        "表單優先探索消融。以 Gadael 為例，開啟表單優先探索時，行覆蓋率為 45.5%、分支覆蓋率為 27.2%，共探索 32 頁；關閉後雖探索 40 頁，行與分支覆蓋率卻降至 36.8% 與 17.8%。此結果表示頁面數量不能代表探索深度。開啟該機制時，代理會持續補齊並送出多欄位表單，因而執行建立、更新及驗證分支；關閉後，代理更常離開尚未完成的表單，增加了頁面數量，卻沒有觸發對應的後端寫入邏輯。",
    )
    replace_prefix(
        doc,
        "逐檔佐證：",
        "逐檔結果支持上述解釋。關閉表單優先探索後，Gadael 的 115 個 api/ 處理器中有 82 個覆蓋率低於 40%，其中 Department.api.js 與 Right.api.js 等建立或更新處理器為 0%。分支覆蓋率的下降幅度大於行覆蓋率，亦符合表單驗證只有在實際送出後才會分成成功與失敗路徑的特性。不過此比較目前只來自 Gadael，仍需在其他表單密集應用重複驗證。",
    )
    replace_prefix(
        doc,
        "據此回答 RQ2。",
        "據此回答 RQ2。兩個 LLM 輔助模組在 Parabank 各自帶來約 4.8 至 5.7 個百分點增益，但同時啟用沒有加成；在 Agilefant 與 4gaBoards 的效果則接近執行間雜訊。規則式模組中，行內編輯與表單優先探索呈現最大的單應用差異。這些結果顯示 LLM 的價值主要在特定的資料依賴工作流，而深層表單操作是較穩定、仍需跨應用重複驗證的主要方向。",
    )
    replace_prefix(
        doc,
        "\nTEMAC 為本文主要基線；",
        "TEMAC 為主要參考基線。由於其程式碼未公開，本文無法在相同硬體、版本與插樁環境下重跑，因此表 5.3 的既有方法數值取自 TEMAC 論文，差異應視為跨研究比較，而不是完全受控的直接實驗。",
    )
    replace_prefix(
        doc,
        "初步觀察。",
        "整體結果。CovWebAgent 在六個受測應用的報告平均行覆蓋率約為 51.9%，TEMAC 論文報告值為 49.71%。Realworld、TimeOff、Parabank、Agilefant 與 4gaBoards 的差異分別約為 +6.0、+2.3、+6.5、+0.3 與 +0.5 個百分點；Gadael 約低 2.5 個百分點。但 Gadael 僅計算伺服器端原始碼，4gaBoards 亦使用較低可比性的量測方式，因此這兩項差異不宜與完全相同量測範圍的結果等量解讀。較可信的結論是 CovWebAgent 在多數可比較應用中達到相近或較高的覆蓋率，而不是所有應用均已證明優於 TEMAC。",
    )
    replace_prefix(
        doc,
        "量測說明（Parabank）。",
        "Parabank 的三次一小時執行為 35.9%、38.9% 與 43.6%，平均約 39.5%，範圍達 7.7 個百分點。此變異表示單次結果容易受登入狀態、交易前置資料建立順序與 LLM 任務選擇影響，因此主表採三次平均。其分支覆蓋率約為 60% 至 65%，高於行覆蓋率，說明代理已多次執行少數交易端點的輸入驗證分支，但尚未展開更多下游功能。",
    )
    replace_prefix(
        doc,
        "覆蓋率飽和分析",
        "覆蓋率時間曲線多呈現前期快速增加、後期趨緩。以代表性的 Parabank 執行為例，前三分鐘由 16.9% 增至約 30%，之後長時間維持相近水準。該次記憶體峰值約 1.5 GB，低於 2.2 GB 限制，且沒有觸發記憶體終止，因此此案例較可能是可達工作流逐漸耗盡，而不是硬體中止。不過單一執行不足以證明所有應用都具有相同上限，圖 5.1 主要用於說明常見趨勢。",
    )
    replace_prefix(
        doc,
        "此飽和來自一個結構性事實",
        "後期未覆蓋程式碼主要位於五類條件之後：（i）角色或憑證限制；（ii）一般 fill 或 click 無法操作的自訂介面元件；（iii）未納入或較難觸發的客戶端程式碼；（iv）需要特定合法資料與多步前置條件的分支；（v）防禦性與例外處理路徑。CovWebAgent 的資源重用、工作流續行、表單優先探索及非文字元件處理分別對應其中部分問題，但仍無法在純黑箱條件下可靠產生所有領域資料與例外情境。",
    )
    replace_prefix(
        doc,
        "因此，天花板並非代理人",
        "因此，延長探索時間不一定能持續增加覆蓋率。越過前期快速探索後，新增覆蓋通常需要更準確的領域輸入、角色切換、非標準元件操作或白箱資訊。本文結果支持資源重用與深層表單處理能提高部分應用的可達性，但不把目前觀察到的平臺值視為固定的理論上限。",
    )
    replace_prefix(
        doc,
        "為與CrawlGuider直接對照",
        "本文另以相同一小時預算及量測分母，在 KeystoneJS、NodeBB 與 TimeOff 比較 CrawlGuider。CovWebAgent 的語句與分支覆蓋率均較高。TimeOff 與 KeystoneJS 為實測對照；NodeBB 的 CrawlGuider 數值因工具未輸出一小時累積值而以另一應用的比例換算，只能作探索性參考，不能與直接實測結果具有相同證據強度。",
    )
    replace_prefix(
        doc,
        "表 5.5　CovWebAgent",
        "表 5.5　CovWebAgent 與 CrawlGuider 的語句及分支覆蓋率（%，一小時預算）。TimeOff 與 KeystoneJS 使用相同量測框架直接重跑；NodeBB 的 CrawlGuider 數值為估計值，以星號標示，不納入主要結論。",
    )
    replace_prefix(
        doc,
        "據此回答 RQ3。",
        "據此回答 RQ3。CovWebAgent 的六應用報告平均為 51.9%，高於 TEMAC 論文的 49.71%；在量測範圍較一致的應用中，多數結果持平或較高。然而，TEMAC 無法在相同環境重跑，Gadael 與 4gaBoards 具有量測範圍限制，NodeBB 的 CrawlGuider 值亦為估計。因此，本文結論限定為 CovWebAgent 在目前協定下具有競爭力，且在若干應用呈現明顯增益，不宣稱已全面優於所有既有方法。",
    )
    replace_prefix(
        doc,
        "比較可重現性。",
        "比較可重現性。TEMAC 未公開程式碼，本文只能引用其論文數值。不同原始碼版本、插樁範圍與環境可能影響絕對覆蓋率，因此跨研究的小幅差異應保守解讀。Gadael 的 server-source-only 與 4gaBoards 的較低可比性量測另構成限制。主要結果採一小時、三次平均；n=1 的消融只作趨勢描述。",
    )

    # 結論同步收斂主張。
    replace_prefix(
        doc,
        "CovWebAgent 把自主 Web GUI 測試",
        "CovWebAgent 將覆蓋率導向的 Web GUI 測試分成低成本的一般探索與條件式的深層工作流處理。系統以結構化觀察、Web 狀態圖、任務規劃樹及資源池保存跨頁面狀態，並以規則式策略完成大部分操作；LLM 只在可執行工作流或探索停滯時協助規劃與排序。覆蓋率蒐集流程則以固定分母及量測範圍標記維持結果可解讀性。",
    )
    replace_prefix(
        doc,
        "主要發現。",
        "主要發現。CovWebAgent 的六應用報告平均行覆蓋率約為 51.9%。兩個 LLM 輔助模組在 Parabank 各自帶來明顯增益，但同時啟用沒有加成，且在另外兩個消融應用的效果接近雜訊。行內編輯與表單優先探索呈現最大的單應用差異，說明完成實際寫入工作流比單純增加頁面數更重要。由於部分消融為 n=1，且 Gadael 與 4gaBoards 的量測範圍受限，本文將結論限定為目前資料支持的效果大小與趨勢。",
    )

    # 參考文獻：展開作者；有正式出版版本者改引出版物。
    references = {
        "[2]": '[2] R. K. Yandrapally and A. Mesbah, “Fragment-Based Test Generation for Web Apps,” IEEE Transactions on Software Engineering, vol. 49, 2023, doi: 10.1109/TSE.2022.3171295.',
        "[3]": '[3] Y. Zheng, Y. Liu, X. Xie, Y. Liu, L. Ma, J. Hao, and Y. Liu, “Automatic Web Testing Using Curiosity-Driven Reinforcement Learning,” in Proceedings of the 43rd IEEE/ACM International Conference on Software Engineering (ICSE), 2021, pp. 423–435, doi: 10.1109/ICSE43902.2021.00048.',
        "[4]": '[4] Z. Gu, C. Liu, G. Wu, Y. Zhang, C. Yang, Z. Liang, W. Chen, and J. Wei, “Deep Reinforcement Learning for Automated Web GUI Testing,” arXiv preprint arXiv:2504.19237, 2025, doi: 10.48550/arXiv.2504.19237.',
        "[5]": '[5] C. Liu, Z. Gu, G. Wu, Y. Zhang, J. Wei, and T. Xie, “TEMAC: Multi-Agent Collaboration for Automated Web GUI Testing,” arXiv preprint arXiv:2506.00520, 2025, doi: 10.48550/arXiv.2506.00520.',
        "[6]": '[6] Y. Qin, Y. Ye, J. Fang, H. Wang, S. Liang, S. Tian, J. Zhang, J. Li, Y. Li, S. Huang, W. Zhong, K. Li, J. Yang, Y. Miao, W. Lin, L. Liu, X. Jiang, Q. Ma, J. Li, X. Xiao, K. Cai, C. Li, Y. Zheng, C. Jin, C. Li, X. Zhou, M. Wang, H. Chen, Z. Li, H. Yang, H. Liu, F. Lin, T. Peng, X. Liu, and G. Shi, “UI-TARS: Pioneering Automated GUI Interaction with Native Agents,” arXiv preprint arXiv:2501.12326, 2025, doi: 10.48550/arXiv.2501.12326.',
        "[7]": '[7] K. Yang, Y. Liu, S. Chaudhary, R. Fakoor, P. Chaudhari, G. Karypis, and H. Rangwala, “AgentOccam: A Simple Yet Strong Baseline for LLM-Based Web Agents,” in Proceedings of the 13th International Conference on Learning Representations (ICLR), 2025.',
        "[8]": '[8] S. Zhou, F. F. Xu, H. Zhu, X. Zhou, R. Lo, A. Sridhar, X. Cheng, T. Ou, Y. Bisk, D. Fried, U. Alon, and G. Neubig, “WebArena: A Realistic Web Environment for Building Autonomous Agents,” in Proceedings of the 12th International Conference on Learning Representations (ICLR), 2024.',
        "[9]": '[9] X. Deng, Y. Gu, B. Zheng, S. Chen, S. Stevens, B. Wang, H. Sun, and Y. Su, “Mind2Web: Towards a Generalist Agent for the Web,” in Advances in Neural Information Processing Systems, vol. 36, Datasets and Benchmarks Track, 2023.',
        "[10]": '[10] S. Wang, S. Wang, Y. Fan, X. Li, and Y. Liu, “Leveraging Large Vision-Language Model for Better Automatic Web GUI Testing,” in Proceedings of the 40th IEEE International Conference on Software Maintenance and Evolution (ICSME), 2024, pp. 125–137, doi: 10.1109/ICSME58944.2024.00022.',
        "[13]": '[13] Z. Liu, C. Chen, J. Wang, M. Chen, B. Wu, X. Che, D. Wang, and Q. Wang, “Make LLM a Testing Expert: Bringing Human-Like Interaction to Mobile GUI Testing via Functionality-Aware Decisions,” in Proceedings of the 46th IEEE/ACM International Conference on Software Engineering (ICSE), 2024, pp. 1222–1234, doi: 10.1145/3597503.3639180.',
        "[14]": '[14] J. Wang, Y. Huang, C. Chen, Z. Liu, S. Wang, and Q. Wang, “Software Testing With Large Language Models: Survey, Landscape, and Vision,” IEEE Transactions on Software Engineering, vol. 50, no. 4, pp. 911–936, 2024, doi: 10.1109/TSE.2024.3368208.',
        "[16]": '[16] A. Chevrot, A. Vernotte, J.-R. Falleri, X. Blanc, B. Legeard, and A. Cretin, “Are Autonomous Web Agents Good Testers?” Proceedings of the ACM on Software Engineering, vol. 2, no. ISSTA, pp. 206–228, 2025, doi: 10.1145/3728879.',
        "[18]": '[18] B. Zheng, B. Gou, J. Kil, H. Sun, and Y. Su, “GPT-4V(ision) Is a Generalist Web Agent, if Grounded,” in Proceedings of the 41st International Conference on Machine Learning (ICML), Proceedings of Machine Learning Research, vol. 235, 2024, pp. 61349–61385.',
    }
    for key, value in references.items():
        replace_prefix(doc, key + " ", value)

    # 表格中的量測範圍與數值一致性。
    table11 = doc.tables[11]
    for row in table11.rows:
        if row.cells[0].text.strip() == "Parabank":
            row.cells[1].text = "≈39.5"
        if row.cells[0].text.strip() == "Agilefant":
            row.cells[1].text = "≈39.0"

    # 全文常見但不自然的用語改為直接說法；保留程式旗標與 profile 名稱。
    replacements = [
        ("動態注意力稽核（動態注意力稽核）", "LLM 導引的探索優先序調整"),
        ("動態注意力稽核", "LLM 導引的探索優先序調整"),
        ("注意力稽核", "探索優先序調整"),
        ("針對式任務窗", "覆蓋率導向任務規劃"),
        ("目標任務窗", "覆蓋率導向任務規劃"),
        ("針對式窗", "覆蓋率導向任務規劃"),
        ("LLM 決策掛鉤", "LLM 輔助模組"),
        ("LLM 掛鉤", "LLM 輔助模組"),
        ("兩掛鉤", "兩個模組"),
        ("單掛鉤", "單一模組"),
        ("輔助掛鉤", "輔助模組"),
        ("證據閘門", "明確觸發條件"),
        ("工作流閘門", "工作流觸發條件"),
        ("輸入多樣性戰役", "多樣化輸入測試"),
        ("探索塌縮", "探索陷入局部迴圈"),
        ("狀態變更重放", "狀態變更後重訪"),
        ("情境重置", "瀏覽器狀態重設"),
        ("變更感知重訪", "狀態變更後重訪"),
        ("前沿佇列", "待探索頁面佇列"),
        ("blocked-frontier", "受阻頁面佇列"),
        ("Blocked-frontier", "受阻頁面佇列"),
        ("頁面族", "頁面群組"),
        ("族層級", "頁面群組層級"),
        ("Entity-chain 冷卻", "同一資料物件相關頁面之暫時降權"),
        ("實體鏈冷卻", "同一資料物件相關頁面之暫時降權"),
        ("Widget Teacher", "非文字元件互動處理"),
        ("widget 互動教學", "非文字元件互動處理"),
        ("form-focus 深度守衛", "表單優先探索機制"),
        ("form-focus", "表單優先探索"),
        ("inline-edit 互動", "行內編輯互動"),
        ("表單專注", "表單優先探索"),
        ("表單完整性接地", "表單完整性檢查"),
        ("完整性接地", "完整性檢查"),
        ("資源依賴反推鏈", "資源前置條件推理流程"),
        ("資源依賴反推", "資源前置條件推理"),
        ("「穿越迷宮的線」", "資源依賴關係"),
        ("資源依賴之線", "資源依賴關係"),
        ("策略只吃", "策略只使用"),
        ("只吃", "只使用"),
        ("打通", "完成"),
        ("吐出壞動作", "產生無效動作"),
        ("掉分", "覆蓋率下降"),
        ("拿掉", "移除"),
        ("關掉", "關閉"),
        ("打開", "啟用"),
        ("鋪得更廣但更淺", "造訪較多頁面但未完成深層工作流"),
        ("一味擴大", "只擴大"),
        ("假進展", "無實質工作流變化"),
        ("死胡同", "無後續收益的狀態"),
        ("終局策略", "探索結束階段策略"),
        ("——", "；"),
        (" — ", "："),
    ]
    for old, new in replacements:
        replace_all(doc, old, new)

    doc.save(DOCX)
    print(f"backup: {BACKUP}")
    print(f"updated: {DOCX}")


if __name__ == "__main__":
    main()
