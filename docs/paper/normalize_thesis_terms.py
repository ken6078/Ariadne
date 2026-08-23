from __future__ import annotations

import shutil
import zipfile
from pathlib import Path

from lxml import etree


DOCX = Path(__file__).with_name("覆蓋率導向之 LLM 代理人於網頁應用程式探索之研究_final.docx")
BACKUP = DOCX.with_name(DOCX.stem + "_術語修改前備份.docx")
TEMP = DOCX.with_suffix(".tmp.docx")

# Longest phrases go first. Implementation identifiers and established system names
# (CovWebAgent, Sitemap, PlanTree, profile/env names) are intentionally retained.
REPLACEMENTS = [
    ("探索優先序調整ed exploration", "form-focused exploration"),
    ("表單優先探索ed exploration", "form-focused exploration"),
    ("稽核只重新加權", "此模組只重新加權"),
    ("每次稽核一個有界呼叫", "每次調整僅進行一次有界呼叫"),
    ("稽核反轉此判斷", "此模組反轉此判斷"),
    ("稽核本身", "此模組本身"),
    ("稽核開之基準", "模組開啟之基準"),
    ("稽核關", "模組關閉"),
    ("稽核之價值", "此模組的價值"),
    ("受阻頁面佇列 啟動", "啟用受阻頁面佇列"),
    ("某頁面群組 被", "某頁面群組被"),
    ("關閉 表單優先探索機制", "關閉表單優先探索機制"),
    ("表單提交深度族", "深層表單處理機制"),
    ("家族局部（B3）", "頁面群組內優先探索（B3）"),
    ("工作流閘門（B6）", "工作流觸發條件（B6）"),
    ("探索陷入局部迴圈成圍繞", "探索陷入圍繞"),
    ("A LLM-guided", "An LLM-guided"),
    ("表單優先探索ed exploration", "form-focused exploration"),
    ("(inline-edit interaction, 表單優先探索, and completeness of submission)",
     "(inline editing, form-focused exploration, and complete form submission)"),
    ("各 LLM 輔助模組與模組各貢獻", "各 LLM 輔助模組分別貢獻"),
    ("明確觸發條件觸發時", "符合明確觸發條件時"),
    ("由明確觸發條件觸發", "符合明確觸發條件"),
    ("用這條線——", "用此關係——"),
    ("某區域已塌縮成低收益迴圈", "某區域已陷入低收益迴圈"),
    ("表單提交深度：表單專注與完整性檢查", "表單提交深度：表單優先探索與完整性檢查"),
    ("以兩個恆常開啟之規則式選項實現表單專注", "以兩個恆常開啟之規則式選項實現表單優先探索"),
    ("表單專注開啟時", "表單優先探索開啟時"),
    ("表單專注與 inline-edit", "表單優先探索與 inline-edit"),
    ("表單專注、inline-edit", "表單優先探索、inline-edit"),
    ("族、實體鏈、role-／auth-blocked 待探索頁面佇列", "頁面群組、資料實體關聯、因角色或登入狀態而受阻的頁面佇列"),
    ("被加權的族獲", "被加權的頁面群組獲"),
    ("被降權的 族獲", "被降權的頁面群組獲"),
    ("同一族/URL", "同一頁面群組或 URL"),
    ("整個族 降權", "整個頁面群組降權"),
    ("佇列/族的探索優先序", "佇列與頁面群組的探索優先序"),
    ("的LLM 導引", "的 LLM 導引"),
    ("與LLM 導引", "與 LLM 導引"),
    ("表單優先探索 與", "表單優先探索與"),
    ("（行內編輯（inline editing）互動、", "（行內編輯（inline editing）、"),
    ("加入 瀏覽器狀態重設", "加入瀏覽器狀態重設"),
    ("§3.4.5 之 自訂", "§3.4.5 之自訂"),
    ("與 自訂介面", "與自訂介面"),
    ("與 表單優先", "與表單優先"),
    ("排入 頁面群組切換 佇列", "排入頁面群組切換佇列"),
    ("動態注意力稽核（動態注意力稽核）", "LLM 導引的探索優先序調整"),
    ("dynamic attention audit", "LLM-guided exploration reprioritization"),
    ("Dynamic attention audit", "LLM-guided exploration reprioritization"),
    ("動態注意力稽核", "LLM 導引的探索優先序調整"),
    ("注意力稽核", "探索優先序調整"),
    ("輸入多樣性戰役（input diversity campaign）", "多樣化輸入測試（input diversity testing）"),
    ("輸入多樣性戰役", "多樣化輸入測試"),
    ("資源依賴反推鏈", "資源前置條件推理流程"),
    ("資源依賴反推之驗證", "資源前置條件推理之驗證"),
    ("資源依賴反推能力", "資源前置條件推理能力"),
    ("資源依賴反推", "資源前置條件推理"),
    ("生產者／消費者的資源依賴之線", "資源產生與使用之間的依賴關係"),
    ("資源依賴之線", "資源依賴關係"),
    ("——即「穿越迷宮的線」——", ""),
    ("「穿越迷宮的線」", "資源依賴關係"),
    ("狀態變更重放與情境重置", "狀態變更後重訪與瀏覽器狀態重設"),
    ("狀態變更重放", "狀態變更後重訪"),
    ("情境重置重放", "重設瀏覽器狀態後重訪"),
    ("情境重置", "瀏覽器狀態重設"),
    ("變更感知重訪", "狀態變更後重訪"),
    ("探索塌縮（Exploration collapse）", "探索陷入局部迴圈（local exploration loop）"),
    ("探索塌縮", "探索陷入局部迴圈"),
    ("證據閘門", "明確觸發條件"),
    ("目標任務窗", "覆蓋率導向任務規劃模組"),
    ("針對式任務窗", "覆蓋率導向任務規劃模組"),
    ("targeted 任務窗", "覆蓋率導向任務規劃模組"),
    ("針對式窗", "覆蓋率導向任務規劃模組"),
    ("LLM 決策掛鉤", "LLM 輔助模組"),
    ("LLM 掛鉤", "LLM 輔助模組"),
    ("兩掛鉤", "兩個模組"),
    ("單掛鉤", "單一模組"),
    ("輔助掛鉤", "輔助模組"),
    ("掛鉤因子", "模組因子"),
    ("實體鏈冷卻", "同一資料實體相關頁面之暫時降權"),
    ("blocked-frontier", "受阻頁面佇列"),
    ("前沿佇列", "待探索頁面佇列"),
    ("族層級低收益降權", "低收益頁面群組降權"),
    ("頁面族", "頁面群組"),
    ("族優先", "頁面群組優先"),
    ("family-breakthrough", "頁面群組切換"),
    ("結構接地", "結構化介面操作"),
    ("表單完整性接地", "表單完整性檢查"),
    ("完整性接地", "完整性檢查"),
    ("工作流機會偵測", "可執行工作流偵測"),
    ("工作流機會", "可執行工作流"),
    ("Widget Teacher", "自訂介面元件處理機制"),
    ("widget 互動教學", "自訂介面元件互動處理"),
    ("表單專注（form-focus）", "表單優先探索（form-focused exploration）"),
    ("form-focus 深度守衛", "表單優先探索機制"),
    ("form-focus 與", "表單優先探索與"),
    ("form-focus、", "表單優先探索、"),
    ("inline-edit 互動", "行內編輯（inline editing）互動"),
]


def replace_in_paragraph(paragraph: etree._Element, old: str, new: str) -> int:
    texts = paragraph.xpath('.//*[local-name()="t"]')
    count = 0
    while True:
        values = [node.text or "" for node in texts]
        joined = "".join(values)
        start = joined.find(old)
        if start < 0:
            return count
        end = start + len(old)
        offsets = []
        pos = 0
        for value in values:
            offsets.append((pos, pos + len(value)))
            pos += len(value)
        touched = [i for i, (a, b) in enumerate(offsets) if a < end and b > start]
        if not touched:
            return count
        first, last = touched[0], touched[-1]
        first_a, _ = offsets[first]
        last_a, _ = offsets[last]
        prefix = values[first][: start - first_a]
        suffix = values[last][end - last_a :]
        texts[first].text = prefix + new + (suffix if first == last else "")
        for i in range(first + 1, last):
            texts[i].text = ""
        if last != first:
            texts[last].text = suffix
        count += 1


def main() -> None:
    if not BACKUP.exists():
        shutil.copy2(DOCX, BACKUP)

    totals = {old: 0 for old, _ in REPLACEMENTS}
    with zipfile.ZipFile(DOCX, "r") as src, zipfile.ZipFile(TEMP, "w") as dst:
        for item in src.infolist():
            data = src.read(item.filename)
            if item.filename.startswith("word/") and item.filename.endswith(".xml"):
                root = etree.fromstring(data)
                for paragraph in root.xpath('.//*[local-name()="p"]'):
                    for old, new in REPLACEMENTS:
                        totals[old] += replace_in_paragraph(paragraph, old, new)
                data = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
            dst.writestr(item, data)
    TEMP.replace(DOCX)
    print(f"backup: {BACKUP}")
    print(f"updated: {DOCX}")
    for old, count in totals.items():
        if count:
            print(f"{count:>3}  {old}")


if __name__ == "__main__":
    main()
