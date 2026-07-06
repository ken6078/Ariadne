#!/usr/bin/env python3
"""Create a minimal, idempotent Gadael domain fixture for exploration runs.

The auth bootstrap only guarantees that an admin can log in.  For coverage
exploration, an empty Gadael install is still a poor target: many admin/account
workflows have no departments, leave collections, rights, or ordinary users to
operate on.  This script creates that starter domain through Gadael's own REST
API so the AUT state is realistic while keeping the fixture small and stable.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from http.cookiejar import CookieJar
from typing import Any, Dict, Iterable, List, Optional


BASE_URL = os.environ.get("GADAEL_BASE_URL") or "http://localhost:3201"
BASE_URL = BASE_URL.rstrip("/")

ADMIN_USERNAME = os.environ.get("AUTH_BOOTSTRAP_USERNAME", "").strip()
ADMIN_PASSWORD = os.environ.get("AUTH_BOOTSTRAP_PASSWORD", "")

DEPARTMENT_NAME = os.environ.get("GADAEL_BOOTSTRAP_DEPARTMENT", "QA Research")
COLLECTION_NAME = os.environ.get("GADAEL_BOOTSTRAP_COLLECTION", "Research Collection")
RIGHT_NAME = os.environ.get("GADAEL_BOOTSTRAP_RIGHT", "Research Annual Leave")
SEED_USER_EMAIL = os.environ.get("GADAEL_BOOTSTRAP_USER", "seed.user@example.invalid")
SEED_USER_PASSWORD = os.environ.get("GADAEL_BOOTSTRAP_USER_PASSWORD", "SeedPass123!")
START_DATE = os.environ.get("GADAEL_BOOTSTRAP_START_DATE", "2026-01-01")


class GadaelClient:
    def __init__(self, base_url: str) -> None:
        self.base_url = base_url
        self.cookies = CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cookies))

    def request(self, method: str, path: str, payload: Optional[Dict[str, Any]] = None) -> Any:
        url = self.base_url + path
        data = None
        headers = {"Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self.opener.open(req, timeout=30) as resp:
                body = resp.read().decode("utf-8")
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"{method} {path} failed with HTTP {exc.code}: {detail[:300]}") from exc
        if not body.strip():
            return None
        return json.loads(body)

    def get(self, path: str, query: Optional[Dict[str, str]] = None) -> Any:
        if query:
            path = f"{path}?{urllib.parse.urlencode(query)}"
        return self.request("GET", path)

    def post(self, path: str, payload: Dict[str, Any]) -> Any:
        return self.request("POST", path, payload)

    def put(self, path: str, payload: Dict[str, Any]) -> Any:
        return self.request("PUT", path, payload)


def _log(message: str) -> None:
    print(f"[DomainBootstrap] {message}", flush=True)


def _as_list(body: Any) -> List[Dict[str, Any]]:
    if isinstance(body, list):
        return [item for item in body if isinstance(item, dict)]
    if isinstance(body, dict):
        for key in ("items", "results", "rows", "data"):
            value = body.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
        return [body]
    return []


def _ref_id(value: Any) -> str:
    if isinstance(value, dict):
        return str(value.get("_id") or value.get("id") or "")
    if value is None:
        return ""
    return str(value)


def _find_exact(
    client: GadaelClient,
    path: str,
    field: str,
    expected: str,
    *,
    query_key: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    query = {query_key or field: expected}
    try:
        candidates = _as_list(client.get(path, query))
    except RuntimeError:
        candidates = _as_list(client.get(path))
    for item in candidates:
        if str(item.get(field) or "") == expected:
            return item
    if query_key is not None:
        for item in _as_list(client.get(path)):
            if str(item.get(field) or "") == expected:
                return item
    return None


def _require_id(entity: Dict[str, Any], label: str) -> str:
    entity_id = _ref_id(entity)
    if not entity_id:
        raise RuntimeError(f"{label} did not expose an _id")
    return entity_id


def _login(client: GadaelClient) -> None:
    if not ADMIN_USERNAME or not ADMIN_PASSWORD:
        raise RuntimeError("AUTH_BOOTSTRAP_USERNAME/PASSWORD are required for Gadael domain bootstrap")
    response = client.post(
        "/rest/anonymous/formlogin",
        {"username": ADMIN_USERNAME, "password": ADMIN_PASSWORD},
    )
    outcome = response.get("$outcome") if isinstance(response, dict) else None
    if not isinstance(outcome, dict) or outcome.get("success") is not True:
        raise RuntimeError("Gadael admin login failed during domain bootstrap")
    _log("Verified admin session")


def _ensure_department(client: GadaelClient) -> Dict[str, Any]:
    existing = _find_exact(client, "/rest/admin/departments", "name", DEPARTMENT_NAME)
    if existing:
        _log(f"Department exists: {DEPARTMENT_NAME}")
        return existing
    created = client.post(
        "/rest/admin/departments",
        {"name": DEPARTMENT_NAME, "minActiveUsers": 1},
    )
    _log(f"Created department: {DEPARTMENT_NAME}")
    return created


def _ensure_collection(client: GadaelClient) -> Dict[str, Any]:
    existing = _find_exact(client, "/rest/admin/collections", "name", COLLECTION_NAME)
    if existing:
        _log(f"Collection exists: {COLLECTION_NAME}")
        return existing
    created = client.post(
        "/rest/admin/collections",
        {
            "name": COLLECTION_NAME,
            "attendance": 100,
            "businessDays": {"1": True, "2": True, "3": True, "4": True, "5": True},
            "useWorkschedule": False,
        },
    )
    _log(f"Created collection: {COLLECTION_NAME}")
    return created


def _ensure_right(client: GadaelClient) -> Dict[str, Any]:
    existing = _find_exact(client, "/rest/admin/rights", "name", RIGHT_NAME)
    if existing:
        _log(f"Right exists: {RIGHT_NAME}")
        return existing
    created = client.post(
        "/rest/admin/rights",
        {
            "name": RIGHT_NAME,
            "description": "Seeded by AgentOccam domain bootstrap",
            "quantity": 10,
            "quantity_unit": "D",
            "activeFor": "account",
            "require_approval": False,
            "hide": False,
            "rules": [],
            "addMonthly": {"quantity": None},
            "consumption": "businessDays",
        },
    )
    _log(f"Created right: {RIGHT_NAME}")
    return created


def _iter_ref_ids(values: Iterable[Any]) -> Iterable[str]:
    for value in values:
        ref = _ref_id(value)
        if ref:
            yield ref


def _ensure_beneficiary(client: GadaelClient, right_id: str, collection_id: str) -> None:
    collection = _find_exact(client, "/rest/admin/collections", "name", COLLECTION_NAME)
    rights = collection.get("rights") if isinstance(collection, dict) else []
    if isinstance(rights, list) and right_id in set(_iter_ref_ids(rights)):
        _log("Right is already assigned to collection")
        return
    client.post(
        "/rest/admin/beneficiaries",
        {"right": {"_id": right_id}, "ref": "RightCollection", "document": collection_id},
    )
    _log("Assigned right to collection")


def _ensure_user(client: GadaelClient, department_id: str) -> Dict[str, Any]:
    existing = _find_exact(client, "/rest/admin/users", "email", SEED_USER_EMAIL, query_key="email")
    if existing:
        _log("Seed account user exists")
        return _repair_seed_user(client, existing, department_id)
    created = client.post(
        "/rest/admin/users",
        _seed_user_payload(department_id),
    )
    _log("Created seed account user")
    return created


def _seed_user_payload(department_id: str) -> Dict[str, Any]:
    return {
        "firstname": "Seed",
        "lastname": "User",
        "email": SEED_USER_EMAIL,
        "username": SEED_USER_EMAIL,
        "newpassword": SEED_USER_PASSWORD,
        "newpassword2": SEED_USER_PASSWORD,
        "isActive": True,
        "isAccount": True,
        "isManager": True,
        "isAdmin": False,
        "department": {"_id": department_id},
        "roles": {"account": {}, "manager": {"department": [department_id]}},
    }


def _repair_seed_user(client: GadaelClient, user: Dict[str, Any], department_id: str) -> Dict[str, Any]:
    """Make an existing seed user loginable and role-bearing.

    Earlier fixtures could leave the user present but inactive or without a
    password confirmation.  Keep this idempotent so every run starts from a
    known-good ordinary account.
    """
    user_id = _ref_id(user)
    payload = dict(_seed_user_payload(department_id))
    if user_id:
        payload["_id"] = user_id
        for method_name, updater in (
            ("PUT", client.put),
            ("POST", client.post),
        ):
            try:
                updated = updater(f"/rest/admin/users/{urllib.parse.quote(user_id)}", payload)
                _log(f"Repaired seed account user via {method_name}")
                return updated if isinstance(updated, dict) else (
                    _find_exact(client, "/rest/admin/users", "email", SEED_USER_EMAIL, query_key="email") or user
                )
            except RuntimeError:
                continue
    _log("Seed account user repair endpoint unavailable; using existing record")
    return _find_exact(client, "/rest/admin/users", "email", SEED_USER_EMAIL, query_key="email") or user


def _account_id(user: Dict[str, Any]) -> str:
    roles = user.get("roles") if isinstance(user.get("roles"), dict) else {}
    account = roles.get("account") if isinstance(roles, dict) else None
    return _ref_id(account)


def _ensure_account_collection(client: GadaelClient, user: Dict[str, Any], collection_id: str) -> None:
    account_id = _account_id(user)
    if not account_id:
        refreshed = _find_exact(client, "/rest/admin/users", "email", SEED_USER_EMAIL, query_key="email") or user
        account_id = _account_id(refreshed)
    if not account_id:
        raise RuntimeError("Seed user did not expose an account role id")
    existing = _as_list(client.get("/rest/admin/accountcollections", {"account": account_id}))
    for item in existing:
        if _ref_id(item.get("rightCollection")) == collection_id:
            _log("Seed user already has the collection")
            return
    client.post(
        "/rest/admin/accountcollections",
        {"user": _require_id(user, "seed user"), "rightCollection": {"_id": collection_id}, "from": START_DATE},
    )
    _log("Assigned collection to seed user")


def _verify_seed_account_login() -> None:
    client = GadaelClient(BASE_URL)
    response = client.post(
        "/rest/anonymous/formlogin",
        {"username": SEED_USER_EMAIL, "password": SEED_USER_PASSWORD},
    )
    outcome = response.get("$outcome") if isinstance(response, dict) else None
    if not isinstance(outcome, dict) or outcome.get("success") is not True:
        raise RuntimeError("Gadael seed account login failed after domain bootstrap")
    _log("Verified seed account login")


def main() -> int:
    client = GadaelClient(BASE_URL)
    _login(client)
    department = _ensure_department(client)
    collection = _ensure_collection(client)
    right = _ensure_right(client)
    department_id = _require_id(department, "department")
    collection_id = _require_id(collection, "collection")
    right_id = _require_id(right, "right")
    _ensure_beneficiary(client, right_id, collection_id)
    user = _ensure_user(client, department_id)
    _ensure_account_collection(client, user, collection_id)
    _verify_seed_account_login()
    _log("Gadael domain fixture ready")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"[DomainBootstrap] ERROR: {exc}", file=sys.stderr, flush=True)
        raise SystemExit(1)
