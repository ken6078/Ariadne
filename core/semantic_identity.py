"""Deterministic candidate keys, never live target or execution authorization.

NFC preserves compatibility distinctions and punctuation. Case folding and
Unicode whitespace folding only broaden repository discovery. Raw definitions,
DOM evidence, locators and the subsequent compatibility policy remain intact.
"""
import unicodedata


def canonical_semantic_name(value: str) -> str:
    return unicodedata.normalize('NFC', ' '.join(
        unicodedata.normalize('NFC', value).casefold().split()))


def form_candidate_identity(opener: str, submit: str) -> tuple[str, str]:
    return canonical_semantic_name(opener), canonical_semantic_name(submit)
