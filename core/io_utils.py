"""Pure filesystem/serialization helpers.

Extracted from main.py (which is a 27k-line god-module) as the first step of an
incremental architecture cleanup. These are leaf utilities with no dependency on
AgentContext or any runtime state, so they move with zero behavior risk. main.py
re-exports them (``from core.io_utils import *``) so existing ``from main import
_write_json_atomic`` call sites keep working unchanged.
"""

from __future__ import annotations

import json
import os
import tempfile
from typing import Any


def _write_json_atomic(dest_path: str, payload: Any) -> None:
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w",
        dir=os.path.dirname(dest_path),
        delete=False,
        encoding="utf-8",
    ) as tmp_file:
        tmp_path = tmp_file.name
        json.dump(payload, tmp_file, ensure_ascii=False, indent=2)
        tmp_file.flush()
        os.fsync(tmp_file.fileno())
    os.replace(tmp_path, dest_path)


def _append_jsonl_record(dest_path: str, payload: Any) -> None:
    os.makedirs(os.path.dirname(dest_path), exist_ok=True)
    with open(dest_path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(payload, ensure_ascii=False) + "\n")
