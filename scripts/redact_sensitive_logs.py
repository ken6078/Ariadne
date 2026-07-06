#!/usr/bin/env python3
"""Scrub accidental secret expansions from generated launcher artifacts."""
from __future__ import annotations

import argparse
import re
from pathlib import Path


TEXT_SUFFIXES = {".log", ".txt", ".json", ".jsonl", ".md", ".sh"}
TOKEN_PATTERNS = (
    re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bAIza[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bvector@selab\.com\b"),
    re.compile(r"\bselab1623\b"),
)
ASSIGNMENT_PATTERN = re.compile(
    r"(?P<prefix>\b(?:OPENAI_API_KEY(?:_[A-Za-z0-9_]+)?|GEMINI_API_KEY"
    r"(?:_[A-Za-z0-9_]+)?|AUTH_BOOTSTRAP_USERNAME|AUTH_BOOTSTRAP_PASSWORD|AUT_DEMO_PASSWORD)"
    r"\s*=\s*)(?P<quote>['\"]?)(?P<value>[^'\"\s]*)(?P=quote)"
)
BOOTSTRAP_IDENTITY_PATTERN = re.compile(
    r"(?P<prefix>\[AuthBootstrap\] (?:Created Gadael minimal admin account|Verified Gadael admin login):)\s+\S+"
)
FORM_FILL_VALUE_PATTERN = re.compile(
    r"(?P<prefix>\bfill\s+\S+\s+->\s+.*?)\s+=\s*'[^'\n]*'"
    r"(?P<suffix>\s+\(source=[^)]+\))?"
)
IDENTITY_VALUE_PATTERNS = (
    re.compile(r"(?P<prefix>\bAttempting vault admin login as\s+)'[^'\n]*'"),
    re.compile(r"(?P<prefix>\bSuccessfully logged in as\s+)'[^'\n]*'"),
    re.compile(r"(?P<prefix>\bSwitching account to\s+)'[^'\n]*'"),
    re.compile(r"(?P<prefix>\bAttempting direct login as\s+)'[^'\n]*'"),
    re.compile(r"(?P<prefix>\bTrying known credentials:\s+)\S+"),
    re.compile(r"(?P<prefix>\bTrying vault:\s+)\S+"),
    re.compile(r"(?P<prefix>\bRegistered as\s+)\S+"),
    re.compile(r"(?P<prefix>\bCredentialStore has an entry:\s+)\S+"),
    re.compile(r"(?P<prefix>\buser=)[^,\)\n]+"),
)
REDACTED = "[REDACTED]"


def redact_text(text: str) -> str:
    text = ASSIGNMENT_PATTERN.sub(
        lambda match: f"{match.group('prefix')}{match.group('quote')}{REDACTED}{match.group('quote')}",
        text,
    )
    text = BOOTSTRAP_IDENTITY_PATTERN.sub(
        lambda match: f"{match.group('prefix')} {REDACTED}",
        text,
    )
    text = FORM_FILL_VALUE_PATTERN.sub(
        lambda match: f"{match.group('prefix')} = '{REDACTED}'{match.group('suffix') or ''}",
        text,
    )
    for pattern in IDENTITY_VALUE_PATTERNS:
        text = pattern.sub(
            lambda match: f"{match.group('prefix')}{REDACTED}",
            text,
        )
    for pattern in TOKEN_PATTERNS:
        text = pattern.sub(REDACTED, text)
    return text


def candidate_files(paths: list[Path]):
    for path in paths:
        if path.is_file():
            yield path
            continue
        if not path.is_dir():
            continue
        for candidate in path.rglob("*"):
            if candidate.is_file() and candidate.suffix.lower() in TEXT_SUFFIXES:
                yield candidate


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("paths", nargs="+", type=Path)
    args = parser.parse_args()
    changed = 0
    for path in candidate_files(args.paths):
        try:
            source = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        redacted = redact_text(source)
        if redacted != source:
            path.write_text(redacted, encoding="utf-8")
            changed += 1
    print(f"Redacted sensitive values in {changed} generated file(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
