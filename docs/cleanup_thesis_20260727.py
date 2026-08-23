from copy import deepcopy
from pathlib import Path

from docx import Document
from docx.oxml import OxmlElement
from docx.oxml.ns import qn


BASE = Path(__file__).parent
DOCX = BASE / "覆蓋率導向之_LLM_代理人於網頁應用程式探索之研究_final.docx"
BACKUP = BASE / "覆蓋率導向之_LLM_代理人於網頁應用程式探索之研究_final_修改前備份_20260727.docx"


def set_text(p, text):
    if p.runs:
        p.runs[0].text = text
        for run in p.runs[1:]:
            run.text = ""
    else:
        p.add_run(text)


doc = Document(DOCX)
original = Document(BACKUP)

# Word 的目錄與圖表目錄是欄位。先前文字替換會把欄位顯示結果重複附加，
# 因此還原原欄位結構，並設定開啟文件時更新所有欄位。
for i in range(41, 137):
    current = doc.paragraphs[i]._p
    restored = deepcopy(original.paragraphs[i]._p)
    current.getparent().replace(current, restored)

# 只更新欄位的顯示文字節點，不改寫 TOC 欄位碼。
toc_replacements = [
    ("動態注意力稽核", "LLM 導引的探索優先序調整"),
    ("前沿佇列", "待探索頁面佇列"),
    ("輸入多樣性戰役（分支覆蓋的正向終局策略）", "多樣化輸入測試"),
    ("表單提交深度：表單專注與完整性接地", "表單優先探索與送出前完整性檢查"),
    ("非文字控制項之互動學習（Widget Teacher）", "非文字介面元件的互動處理"),
    ("LLM 掛鉤", "LLM 輔助模組"),
    ("掛鉤", "輔助模組"),
    ("從完整系統拿掉某模組掉幾分", "移除單一模組後覆蓋率如何變化"),
    (" — ", "："),
    ("——", "："),
]
for i in range(41, 137):
    nodes = list(doc.paragraphs[i]._p.iter(qn("w:t")))
    for node in nodes:
        value = node.text or ""
        for old, new in toc_replacements:
            value = value.replace(old, new)
        node.text = value
    for j in range(len(nodes) - 1):
        if nodes[j].text == "掛" and nodes[j + 1].text == "鉤":
            nodes[j].text = "輔助"
            nodes[j + 1].text = "模組"
    if i == 64:
        for node in nodes:
            node.text = (node.text or "").replace("非文字控制項之互動學習（", "非文字介面元件的互動處理")
            node.text = (node.text or "").replace("Widget Teacher", "").replace("）", "")
    if i == 129:
        for node in nodes:
            node.text = (node.text or "").replace("輸入多樣性戰役", "多樣化輸入測試")

settings = doc.settings._element
update = settings.find(qn("w:updateFields"))
if update is None:
    update = OxmlElement("w:updateFields")
    settings.append(update)
update.set(qn("w:val"), "true")

rewrites = {
    "A major obstacle to code coverage": "A major obstacle to code coverage in automated GUI testing of modern web applications is not merely the number of pages visited, but whether multi-step workflows with prerequisites can be completed. This thesis presents CovWebAgent, a coverage-guided web exploration agent whose primary executor is rule based. The system maintains a structured page observation, a web-state graph, a task-planning tree, and a resource pool to preserve workflow state across pages. Coverage-directed task planning and LLM-guided exploration reprioritization are invoked only when executable workflows or stagnation signals are detected. Cross-form identifier reuse, inline editing, form-focused exploration, and pre-submission completeness checks improve access to deep server-side logic. Experiments use six open-source web applications, a one-hour budget, and fixed coverage denominators. CovWebAgent achieves a mean line coverage of approximately 51.9%. It matches or exceeds prior methods on most directly comparable applications; Gadael is reported with a server-source-only scope and is therefore not treated as fully equivalent to whole-application measurements. Ablation results show that the gains of the two LLM-assisted modules are concentrated in the workflow-heavy Parabank application and are not additive when both modules are enabled. Across applications, the clearest coverage drivers are the rule-based mechanisms for completing deep form workflows.",
    "Sitemap 是一張逐步建立的有向圖": "Sitemap 是逐步建立的有向圖。每觀察到新的頁面狀態，系統便以 ui_hash 為鍵新增節點；結構相同的狀態會合併為同一節點，以避免重複探索。每次操作造成狀態轉移時，系統新增一條邊，並記錄 action_type、目標定位器與執行結果。更新規則如下：",
    "Mutation-aware 重訪": "狀態變更後重訪。一般情況下，已造訪路由的優先序較低；建立或更新資料後，先前受前置條件限制的頁面可能已可使用，因此系統會提高這些頁面的重訪優先序。例如，建立帳戶或 story 後，代理重新造訪需要該資源的交易或詳細資料頁面。",
    "由明確觸發條件觸發 →": "處理流程依序為：檢查觸發條件、從記憶建立封閉候選集、呼叫一次 LLM 產生有限的提高或降低優先序建議、換算為會隨時間衰減的分數，最後交回規則式驅動器執行。此模組不直接執行瀏覽器動作。",
    "稽核由 ENABLE_ONLINE_ATTENTION_AUDIT": "探索優先序調整由 ENABLE_ONLINE_ATTENTION_AUDIT 啟用。online-attention profile 同時開啟必要的 LLM 規劃基礎功能。每次觸發原因、候選集合、模型輸出及分數變化都記錄於 logs/online_attention_audit_history.json，供事後追蹤。",
    "B9–B12 是與 C1": "B9 至 B12 與資源重用及規劃主張直接相關，優先在 Parabank 與 Agilefant 執行。B11 對應 role-value 與 online-attention 的比較；只有最後生效旗標已由 VERIFY 日誌確認時，才可與消融 A 共用資料。",
    "LLM 輔助模組的收益集中且彼此冗餘。": "LLM 輔助模組的收益集中於特定應用。以 role-value 為基底，覆蓋率導向任務規劃使 Parabank 由 34.7% 提高至 40.4%，LLM 導引的探索優先序調整則提高至 39.5%；在 Agilefant 與 4gaBoards 的差異很小。full-llm 在 Parabank 為 37.5%，低於任一單模組結果，表示兩個模組可能使用相近訊號並競爭相同探索預算。由於其他應用沒有重現相同幅度，本文不把此結果解讀為普遍的 LLM 增益。",
    "探索優先序調整之適用情境與冗餘性。": "探索優先序調整的適用情境。未來可在具有大量建立、更新與跨頁面狀態變化的應用中，檢查探索優先序調整是否能補充覆蓋率導向任務規劃，並分析兩者同時啟用時競爭探索預算的原因。",
    "普遍呈「前段陡升、隨後長時間持平」": "代表性執行呈現前期快速增加、後期趨緩的型態。此曲線與資源監控紀錄一致，表示該次執行的停滯不是由記憶體限制直接造成；是否構成各應用的穩定上限，仍需更多重複實驗確認。",
    "覆蓋率的實際驅動力。": "規則式深層表單處理呈現最大的單應用差異。移除行內編輯後，Agilefant 由約 39% 降至 30.5%；關閉表單優先探索後，Gadael 由 45.5% 降至 36.8%。由於兩項結果分別來自不同應用且部分消融只有單次量測，本文將其解讀為需優先重複驗證的效果，而不是已達統計顯著的跨應用結論。",
    "結構性覆蓋天花板。": "後期覆蓋率受應用結構限制。Parabank 與 Agilefant 在目前量測範圍內高於 TEMAC 的報告值；Gadael 只量測伺服器端原始碼，因此不作完全等價的絕對比較。整體結果顯示，能否完成深層表單與資源前置流程，通常比增加 LLM 呼叫次數更直接影響覆蓋率。",
    "[12] Z. Wang": "[12] Z. Wang, K. Liu, G. Li, and Z. Jin, “HITS: High-Coverage LLM-Based Unit Test Generation via Method Slicing,” in Proceedings of the 39th IEEE/ACM International Conference on Automated Software Engineering (ASE), 2024, doi: 10.1145/3691620.3695501.",
}

for prefix, text in rewrites.items():
    found = [p for p in doc.paragraphs if p.text.startswith(prefix)]
    if not found and any(p.text == text for p in doc.paragraphs):
        continue
    if len(found) != 1:
        raise RuntimeError((prefix, len(found)))
    set_text(found[0], text)

for p in doc.paragraphs:
    if p.text.strip() == "\\":
        set_text(p, "")

for table in doc.tables:
    for row in table.rows:
        for cell in row.cells:
            text = cell.text
            replacements = [
                ("注意力稽核", "探索優先序調整"),
                ("動態注意力稽核", "LLM 導引的探索優先序調整"),
                ("LLM 掛鉤", "LLM 輔助模組"),
                ("掛鉤", "模組"),
                ("針對式任務窗", "覆蓋率導向任務規劃"),
                ("針對式窗", "覆蓋率導向任務規劃"),
                ("前沿佇列", "待探索頁面佇列"),
                ("blocked-frontier", "受阻頁面佇列"),
                ("輸入多樣性戰役", "多樣化輸入測試"),
                ("form-focus", "表單優先探索"),
                ("Widget Teacher", "非文字元件互動處理"),
                ("工作流閘門", "工作流觸發條件"),
                ("online-attention（僅稽核）← 目前最佳", "online-attention（僅探索優先序調整）"),
                ("僅稽核", "僅探索優先序調整"),
                ("稽核的正確單因子對照；＝打破 Parabank/Agilefant 平台的機制", "以共同基底估計此模組效果"),
                ("稽核關", "探索優先序調整關"),
                ("稽核（", "探索優先序調整（"),
                ("＋ 稽核", "＋ 探索優先序調整"),
                ("針對式規劃器", "覆蓋率導向規劃器"),
                ("僅針對式", "僅任務規劃"),
                ("針對式 任務窗", "覆蓋率導向任務規劃"),
                ("targeted 窗關", "覆蓋率導向任務規劃關"),
                ("族優先", "頁面群組優先"),
                ("閘門", "條件"),
            ]
            for old, new in replacements:
                text = text.replace(old, new)
            if text != cell.text:
                cell.text = text

doc.save(DOCX)
print(f"cleaned: {DOCX}")
