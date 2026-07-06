"""Credential Store — persistent JSON-backed storage for accounts.

Remembers credentials across runs so the agent can reuse previously
registered accounts.  Cleared via ``clear.sh`` or ``CredentialStore.clear()``.
"""

from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional


@dataclass
class Credential:
    username: str
    password: str
    status: str = "untested"  # untested | verified | failed
    created_at: float = field(default_factory=time.time)
    last_used: float = 0.0
    fail_count: int = 0
    origin: str = ""              # "login" | "registration" | ""
    verified_url: str = ""        # URL where verification succeeded
    discovered_role: str = ""     # "admin" | "employee" | ""
    company_name: str = ""        # company registered with (if any)


class CredentialStore:
    """JSON file that stores credentials per AUT name."""

    def __init__(self, path: str = "output/credential_store.json") -> None:
        self._path = Path(path)
        self._data: Dict[str, List[dict]] = {}
        self._load()

    # ---- read ----

    def get_credentials(self, aut_name: str) -> List[Credential]:
        entries = self._data.get(aut_name, [])
        creds = [Credential(**e) for e in entries]
        priority = {"verified": 0, "untested": 1, "failed": 2}
        creds.sort(key=lambda c: (priority.get(c.status, 9), -c.last_used))
        return creds

    def get_best(self, aut_name: str) -> Optional[Credential]:
        creds = self.get_credentials(aut_name)
        non_failed = [c for c in creds if c.status != "failed"]
        return non_failed[0] if non_failed else None

    # ---- write ----

    def add(self, aut_name: str, username: str, password: str) -> Credential:
        bucket = self._data.setdefault(aut_name, [])
        for entry in bucket:
            if entry["username"] == username:
                entry["password"] = password
                entry["status"] = "untested"
                self._save()
                return Credential(**entry)
        cred = Credential(username=username, password=password)
        bucket.append(asdict(cred))
        self._save()
        return cred

    def mark_verified(self, aut_name: str, username: str, *,
                      verified_url: str = "", origin: str = "",
                      discovered_role: str = "", company_name: str = "") -> None:
        for entry in self._data.get(aut_name, []):
            if entry["username"] == username:
                entry["status"] = "verified"
                entry["last_used"] = time.time()
                if verified_url:
                    entry["verified_url"] = verified_url
                if origin:
                    entry["origin"] = origin
                if discovered_role:
                    entry["discovered_role"] = discovered_role
                if company_name:
                    entry["company_name"] = company_name
                self._save()
                return

    def mark_failed(self, aut_name: str, username: str) -> None:
        for entry in self._data.get(aut_name, []):
            if entry["username"] == username:
                entry["status"] = "failed"
                entry["fail_count"] = entry.get("fail_count", 0) + 1
                self._save()
                return

    def clear(self) -> None:
        self._data = {}
        if self._path.exists():
            self._path.unlink()

    # ---- persistence ----

    def _load(self) -> None:
        if self._path.exists():
            try:
                self._data = json.loads(self._path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                self._data = {}

    def _save(self) -> None:
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._path.write_text(
            json.dumps(self._data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
