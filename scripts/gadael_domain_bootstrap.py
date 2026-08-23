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
# The right renewal must span the run's clock plus future-dated requests. Default
# to a wide window; the recipe files leave a couple of weeks ahead of "now".
RENEWAL_START_YEAR = os.environ.get("GADAEL_BOOTSTRAP_RENEWAL_START_YEAR", "2026")
RENEWAL_FINISH_YEAR = os.environ.get("GADAEL_BOOTSTRAP_RENEWAL_FINISH_YEAR", "2027")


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
    # minActiveUsers must be 0: the seed account is the department's only member,
    # and a non-zero floor makes Gadael reject its leave request ("N people must
    # be available in the department"), leaving the request wizard's final Save a
    # no-op — the exact wall that blocked the account leave workflow.
    existing = _find_exact(client, "/rest/admin/departments", "name", DEPARTMENT_NAME)
    if existing:
        dep_id = _ref_id(existing)
        if dep_id and int(existing.get("minActiveUsers", 0) or 0) != 0:
            try:
                client.put(
                    f"/rest/admin/departments/{urllib.parse.quote(dep_id)}",
                    {"_id": dep_id, "name": DEPARTMENT_NAME, "minActiveUsers": 0},
                )
                _log("Lowered department minActiveUsers to 0")
            except RuntimeError as exc:
                _log(f"Could not lower minActiveUsers: {exc}")
        else:
            _log(f"Department exists: {DEPARTMENT_NAME}")
        return existing
    created = client.post(
        "/rest/admin/departments",
        {"name": DEPARTMENT_NAME, "minActiveUsers": 0},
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


def _resolve_type_id(client: GadaelClient) -> str:
    """Resolve the leave TYPE the seeded right belongs to.

    A right without a type is silently unusable: the account absence wizard
    groups rights by type (services/absence-edit.js `getNextButtonJob`):

        var type = ar[i].type;
        if (undefined === typesIndex[type._id]) { ... }

    so an undefined type throws "Cannot read properties of undefined (reading
    '_id')" on the accountRights promise. The rights table then renders zero
    rows, `distribution.completed` stays false, Save stays ng-disabled and the
    request can never be POSTed -- by the agent OR by a human. Every built-in
    Gadael right carries a type; ours must too.
    """
    preferred = str(os.environ.get("GADAEL_BOOTSTRAP_TYPE", "") or "").strip()
    types = _as_list(client.get("/rest/admin/types"))
    if not types:
        raise RuntimeError("Gadael exposes no leave types; cannot type the seeded right")
    by_name = {str(t.get("name") or "").strip().lower(): t for t in types}
    for candidate in (preferred, "paid annual leave", "annual leave", "rtt"):
        hit = by_name.get(candidate.strip().lower()) if candidate else None
        if hit and hit.get("_id"):
            _log(f"Using leave type: {hit.get('name')}")
            return str(hit["_id"])
    # Fall back to whatever the built-in "Paid annual leave" right already uses,
    # then to the first type Gadael ships.
    for right in _as_list(client.get("/rest/admin/rights")):
        ref = _ref_id(right.get("type"))
        if ref:
            _log(f"Reusing leave type from right: {right.get('name')}")
            return ref
    first = types[0]
    _log(f"Falling back to leave type: {first.get('name')}")
    return str(first["_id"])


def _ensure_right(client: GadaelClient) -> Dict[str, Any]:
    # require_approval=False: the account leave request auto-approves, so the
    # consumption / distribution server logic runs immediately on submit. Enabling
    # approval instead parked the request in a "waiting" state and lost that
    # coverage (see thesis: the manager-approval path did not pay off).
    type_id = _resolve_type_id(client)
    existing = _find_exact(client, "/rest/admin/rights", "name", RIGHT_NAME)
    if existing:
        # Repair rights seeded before the type was set, so re-runs against an
        # existing volume converge instead of staying permanently unusable.
        if not _ref_id(existing.get("type")):
            payload = {k: v for k, v in existing.items() if k not in {"__v", "renewals", "errors"}}
            payload["type"] = {"_id": type_id}
            client.put(f"/rest/admin/rights/{existing['_id']}", payload)
            _log(f"Repaired missing type on right: {RIGHT_NAME}")
            return _find_exact(client, "/rest/admin/rights", "name", RIGHT_NAME) or existing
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
            "type": {"_id": type_id},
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


def _ensure_right_renewal(client: GadaelClient, right_id: str) -> None:
    """A right grants nothing until a renewal defines its validity period; without
    one the account's available_quantity stays 0 and the leave request cannot be
    saved. Cover a wide window around the run so future-dated requests are valid."""
    existing = _as_list(client.get("/rest/admin/rightrenewals", {"right": right_id}))
    if existing:
        _log("Right renewal exists")
        return
    client.post(
        "/rest/admin/rightrenewals",
        {
            "right": {"_id": right_id},
            "start": f"{RENEWAL_START_YEAR}-01-01T00:00:00.000Z",
            "finish": f"{RENEWAL_FINISH_YEAR}-12-31T23:59:59.000Z",
            "quantity": 25,
        },
    )
    _log("Created right renewal period")


def _ensure_account_calendar(
    client: GadaelClient,
    account_id: str,
    endpoint: str,
    calendar_type: str,
    label: str,
) -> None:
    """Assign a calendar of ``calendar_type`` (nonworkingday / workschedule) to the
    account. Gadael needs both to compute a leave's working periods and deducted
    days — missing either makes the request POST fail ('no configured non-working
    days' / 'no working periods between ...')."""
    try:
        existing = _as_list(client.get(endpoint, {"account": account_id}))
        if existing:
            _log(f"Account {label} calendar already assigned")
            return
    except RuntimeError:
        pass  # some builds 500 on an empty GET; fall through and POST
    calendars = _as_list(client.get("/rest/admin/calendars"))
    match = next((c for c in calendars if str(c.get("type") or "") == calendar_type), None)
    if not match:
        _log(f"No {calendar_type} calendar available to assign")
        return
    cal_id = _ref_id(match)
    try:
        client.post(
            endpoint,
            {"account": account_id, "calendar": {"_id": cal_id}, "from": START_DATE},
        )
        _log(f"Assigned {label} calendar to account: {match.get('name')}")
    except RuntimeError as exc:
        if "duplicate key" in str(exc):
            _log(f"Account {label} calendar already assigned")
        else:
            _log(f"Could not assign {label} calendar: {exc}")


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


def _seed_account_id(client: GadaelClient, user: Dict[str, Any]) -> str:
    """Resolve the seed user's account-role id robustly. The server-side email
    filter on /rest/admin/users is unreliable (it can echo the first user), so
    fall back to listing everyone and matching the email in Python."""
    account_id = _account_id(user)
    if account_id:
        return account_id
    for candidate in _as_list(client.get("/rest/admin/users")):
        if str(candidate.get("email") or "") == SEED_USER_EMAIL:
            return _account_id(candidate)
    return ""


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
    _ensure_right_renewal(client, right_id)
    user = _ensure_user(client, department_id)
    _ensure_account_collection(client, user, collection_id)
    account_id = _seed_account_id(client, user)
    if account_id:
        _ensure_account_calendar(
            client, account_id, "/rest/admin/accountnwdayscalendars", "nonworkingday", "non-working-days"
        )
        _ensure_account_calendar(
            client, account_id, "/rest/admin/accountschedulecalendars", "workschedule", "work-schedule"
        )
    else:
        _log("Could not resolve seed account id; skipped calendar assignments")
    _verify_seed_account_login()
    _log("Gadael domain fixture ready")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"[DomainBootstrap] ERROR: {exc}", file=sys.stderr, flush=True)
        raise SystemExit(1)
