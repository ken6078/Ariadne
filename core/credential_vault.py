"""Credential Vault — isolated store for privileged credentials.

This vault persists privileged accounts (admin, moderator, etc.) in the
knowledge base but exposes only metadata (role names) to LLM prompts.

IMPORTANT: Secrets returned by `reveal_secret` are intended for system-level
use only (session switching). Do NOT expose them to the LLM or logs.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional


@dataclass
class _VaultEntry:
    role: str
    username: str
    password: str
    origin: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)


class CredentialVault:
    """Simple JSON-backed vault that stores credentials per AUT and role.

    API guarantees:
    - `list_roles` returns only role names (no secrets).
    - `reveal_secret` returns the raw entry (username/password) and must be
      called only from trusted system-level code.
    """

    def __init__(self, path: str = "knowledge_base/credential_vault.json") -> None:
        self._path = Path(path)
        self._data: Dict[str, List[Dict[str, Any]]] = {}
        self._load()

    # ---- persistence ----
    def _load(self) -> None:
        if self._path.exists():
            try:
                self._data = json.loads(self._path.read_text(encoding="utf-8"))
            except Exception:
                self._data = {}

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(json.dumps(self._data, indent=2, ensure_ascii=False), encoding="utf-8")

    # ---- write ----
    def add(self, aut_name: str, role: str, username: str, password: str, origin: str = "") -> None:
        self._upsert(aut_name, role, username, password, origin)
        self._save()

    def add_ephemeral(self, aut_name: str, role: str, username: str, password: str, origin: str = "") -> None:
        """Add a credential for this process only without contaminating later runs."""
        self._upsert(aut_name, role, username, password, origin)

    def _upsert(self, aut_name: str, role: str, username: str, password: str, origin: str = "") -> None:
        bucket = self._data.setdefault(aut_name, [])
        for e in bucket:
            if e.get("role") == role and e.get("username") == username:
                e["password"] = password
                e["origin"] = origin or e.get("origin", "")
                e["updated_at"] = time.time()
                return
        bucket.append({
            "role": role,
            "username": username,
            "password": password,
            "origin": origin,
            "created_at": time.time(),
            "updated_at": time.time(),
        })

    # ---- read (metadata-only) ----
    def list_roles(self, aut_name: str) -> List[str]:
        bucket = self._data.get(aut_name, [])
        roles = sorted({e.get("role", "") for e in bucket if e.get("role")})
        return roles

    # ---- read (secrets) ----
    def reveal_secret(self, aut_name: str, role: str) -> Optional[Dict[str, Any]]:
        """Return the first credential matching (aut_name, role) or None.

        NOTE: this returns plaintext password — call only from system-level code.
        """
        bucket = self._data.get(aut_name, [])
        for e in bucket:
            if e.get("role") == role:
                return dict(e)
        return None

    def get_all(self, aut_name: str) -> List[Dict[str, Any]]:
        return list(self._data.get(aut_name, []))

    def remove(self, aut_name: str, role: str, username: Optional[str] = None) -> None:
        bucket = self._data.get(aut_name, [])
        if username:
            self._data[aut_name] = [e for e in bucket if not (e.get("role") == role and e.get("username") == username)]
        else:
            self._data[aut_name] = [e for e in bucket if e.get("role") != role]
        self._save()
