from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Sequence


@dataclass(frozen=True)
class MatchResult:
    selector: str
    score: int
    label: str


class FuzzyMatcher:
    RESOURCE_HINTS: Dict[str, Sequence[str]] = {
        "ACCOUNT": ("email", "username", "user", "account", "login", "signin"),
        "PASSWORD": ("password", "pass", "pwd", "credential"),
        "SUBMIT": ("submit", "login", "sign in", "sign-in", "continue", "send",
                   "confirm", "ok", "save", "agree", "accept", "done", "next", "complete",
                   "發表", "提交", "確認", "送出", "確定", "同意", "登入", "儲存"),
        # Controls that produce a file or a rendered report rather than saving a
        # record. Scored separately from SUBMIT because they share none of its
        # vocabulary and are frequently anchors — under SUBMIT an export link
        # collects the -2 link penalty, matches no hint, and can never clear the
        # score>0 bar, so best_match returns None however good the candidate is.
        "EXPORT": ("export", "download", "generate", "report", "timesheet",
                   "excel", "csv", "xls", "pdf", "backup",
                   "匯出", "下載", "報表", "產生"),
    }

    def best_match(self, candidates: List[Dict[str, str]], semantic_targets: Sequence[str]) -> MatchResult | None:
        best: MatchResult | None = None
        for candidate in candidates:
            selector = str(candidate.get("selector") or "").strip()
            if not selector:
                continue
            # Skip Symfony debug bar elements (sf-dump / sf-toolbar)
            if "sf-dump" in selector or "sf-toolbar" in selector:
                continue

            joined = " ".join(
                [
                    str(candidate.get("placeholder") or ""),
                    str(candidate.get("name") or ""),
                    str(candidate.get("aria_label") or ""),
                    str(candidate.get("text") or ""),
                    str(candidate.get("id") or ""),
                    str(candidate.get("type") or ""),
                    str(candidate.get("value") or ""),
                ]
            ).lower()

            score = 0
            for target in semantic_targets:
                for hint in self.RESOURCE_HINTS.get(target.upper(), (target.lower(),)):
                    if hint in joined:
                        score += 3
                if target.lower() in joined:
                    score += 2

            base_score = int(candidate.get("score") or "0")
            score += base_score

            # Prefer button/input over <a> links for SUBMIT targets —
            # links are navigation, not form submission.
            if "SUBMIT" in (t.upper() for t in semantic_targets):
                tag = str(candidate.get("tag") or "").lower()
                if tag in ("button", "input"):
                    score += 3
                elif tag == "a":
                    score -= 2

            if best is None or score > best.score:
                best = MatchResult(selector=selector, score=score, label=targets_label(semantic_targets))

        if best is None or best.score <= 0:
            return None
        return best


def targets_label(semantic_targets: Sequence[str]) -> str:
    return ",".join(target.upper() for target in semantic_targets)
