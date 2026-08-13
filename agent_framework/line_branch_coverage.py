from __future__ import annotations

import json
import re
from dataclasses import dataclass
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional, Protocol
from urllib.request import urlopen


@dataclass
class LineBranchCoverageSnapshot:
    line_vector: List[bool]
    branch_vector: List[bool]


class ILineBranchCoverageCollector(Protocol):
    def collect(self) -> LineBranchCoverageSnapshot:
        raise NotImplementedError

    def reset(self) -> None:
        raise NotImplementedError


class ITelemetryCollector(ABC):
    @abstractmethod
    def fetch_coverage_data(self) -> Dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def reset_coverage(self) -> None:
        raise NotImplementedError

    @abstractmethod
    def merge_coverage(self, new_data: Dict[str, Any]) -> None:
        raise NotImplementedError

    @abstractmethod
    def get_merged_snapshot(self) -> LineBranchCoverageSnapshot:
        raise NotImplementedError


class IstanbulHttpCoverageCollector:
    """Collect line/branch coverage from Istanbul middleware endpoints."""

    def __init__(
        self,
        base_url: str,
        object_path: str = "/coverage/object",
        reset_path: str = "/coverage/reset",
        timeout_seconds: float = 2.0,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.object_path = object_path
        self.reset_path = reset_path
        self.timeout_seconds = timeout_seconds

    def collect(self) -> LineBranchCoverageSnapshot:
        payload = normalize_istanbul_payload(self._get_json(f"{self.base_url}{self.object_path}"))
        return istanbul_payload_to_snapshot(payload)

    def reset(self) -> None:
        try:
            self._get_json(f"{self.base_url}{self.reset_path}")
        except Exception:
            return

    def _get_json(self, url: str) -> Dict[str, Any]:
        with urlopen(url, timeout=self.timeout_seconds) as response:
            body = response.read().decode("utf-8")
            return json.loads(body)

class IstanbulImplementation(ITelemetryCollector):
    """Prompt-19 aligned telemetry collector for Istanbul middleware or coverage endpoints."""

    def __init__(
        self,
        base_url: str,
        object_path: str = "/coverage/object",
        reset_path: str = "/coverage/reset",
        timeout_seconds: float = 2.0,
    ) -> None:
        self._collector = IstanbulHttpCoverageCollector(
            base_url=base_url,
            object_path=object_path,
            reset_path=reset_path,
            timeout_seconds=timeout_seconds,
        )
        self._merged_line_vector: List[bool] = []
        self._merged_branch_vector: List[bool] = []
        self._merged_payload: Dict[str, Any] = {}

    def fetch_coverage_data(self) -> Dict[str, Any]:
        payload = normalize_istanbul_payload(
            self._collector._get_json(f"{self._collector.base_url}{self._collector.object_path}")
        )
        snapshot = istanbul_payload_to_snapshot(payload)
        return {
            "istanbul_payload": payload,
            "statement_vector": list(snapshot.line_vector),
            "branch_vector": list(snapshot.branch_vector),
        }

    def reset_coverage(self) -> None:
        self._collector.reset()

    def merge_coverage(self, new_data: Dict[str, Any]) -> None:
        raw_payload = normalize_istanbul_payload(new_data.get("istanbul_payload", {}))
        if raw_payload:
            self._merged_payload = merge_istanbul_payloads(self._merged_payload, raw_payload)
            snapshot = istanbul_payload_to_snapshot(self._merged_payload)
            self._merged_line_vector = list(snapshot.line_vector)
            self._merged_branch_vector = list(snapshot.branch_vector)
            return
        statement_vector = [bool(value) for value in new_data.get("statement_vector", [])]
        branch_vector = [bool(value) for value in new_data.get("branch_vector", [])]

        self._merged_line_vector = self._merge_bool_vectors(self._merged_line_vector, statement_vector)
        self._merged_branch_vector = self._merge_bool_vectors(self._merged_branch_vector, branch_vector)

    def merge_external_payload(self, payload: Dict[str, Any]) -> None:
        normalized = normalize_istanbul_payload(payload)
        if not normalized:
            return
        self._merged_payload = merge_istanbul_payloads(self._merged_payload, normalized)
        snapshot = istanbul_payload_to_snapshot(self._merged_payload)
        self._merged_line_vector = list(snapshot.line_vector)
        self._merged_branch_vector = list(snapshot.branch_vector)

    def get_merged_snapshot(self) -> LineBranchCoverageSnapshot:
        return LineBranchCoverageSnapshot(
            line_vector=list(self._merged_line_vector),
            branch_vector=list(self._merged_branch_vector),
        )

    def get_merged_payload(self) -> Dict[str, Any]:
        """Per-file union payload accumulated so far (empty if only vector data
        was merged). Enables post-hoc scope filtering / auditing."""
        return dict(self._merged_payload)

    def scope_counts(self, exclude_pattern: Optional[str] = None) -> Dict[str, int]:
        """Covered/total counts over the merged payload for a scope (optionally
        excluding files matching ``exclude_pattern``). Returns empty dict when no
        per-file payload is available."""
        if not self._merged_payload:
            return {}
        return payload_scope_counts(self._merged_payload, exclude_pattern=exclude_pattern)

    def _merge_bool_vectors(self, old: List[bool], new: List[bool]) -> List[bool]:
        size = max(len(old), len(new))
        merged: List[bool] = []
        for index in range(size):
            old_value = old[index] if index < len(old) else False
            new_value = new[index] if index < len(new) else False
            merged.append(bool(old_value or new_value))
        return merged


def normalize_istanbul_payload(payload: Any) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        return {}
    wrapped = payload.get("coverage")
    if isinstance(wrapped, dict):
        return wrapped
    return payload


def _file_excluded(fname: str, file_cov: Dict[str, Any], exclude_re: Optional[re.Pattern]) -> bool:
    """True if this istanbul file record should be dropped from the scope.

    Matches the exclusion regex against the payload key AND the record's own
    ``path`` field (istanbul keys are usually the relative path, but some
    middlewares key by an opaque id and carry the path inside the record).
    """
    if exclude_re is None:
        return False
    candidates = [str(fname)]
    p = file_cov.get("path")
    if isinstance(p, str):
        candidates.append(p)
    return any(exclude_re.search(c) for c in candidates)


def istanbul_payload_to_snapshot(
    payload: Dict[str, Any], exclude_pattern: Optional[str] = None
) -> LineBranchCoverageSnapshot:
    exclude_re = re.compile(exclude_pattern) if exclude_pattern else None
    line_values: List[Any] = []
    branch_values: List[Any] = []
    if isinstance(payload, dict):
        for fname in sorted(payload.keys()):
            file_cov = payload.get(fname) or {}
            if not isinstance(file_cov, dict):
                continue
            if not looks_like_istanbul_file_coverage(file_cov):
                continue
            if _file_excluded(fname, file_cov, exclude_re):
                continue
            s_dict = file_cov.get("s") or {}
            if isinstance(s_dict, dict) and s_dict:
                for s_key in sorted(s_dict.keys(), key=_stable_key):
                    s_val = s_dict.get(s_key)
                    if isinstance(s_val, list):
                        line_values.extend(flatten_istanbul_values(s_val))
                    else:
                        line_values.append(s_val)
            b_dict = file_cov.get("b") or {}
            if isinstance(b_dict, dict) and b_dict:
                for b_key in sorted(b_dict.keys(), key=_stable_key):
                    b_val = b_dict.get(b_key)
                    branch_values.extend(flatten_istanbul_values(b_val))

    return LineBranchCoverageSnapshot(
        line_vector=[coerce_coverage_value_to_bool(value) for value in line_values],
        branch_vector=[coerce_coverage_value_to_bool(value) for value in branch_values],
    )


def payload_scope_counts(
    payload: Dict[str, Any], exclude_pattern: Optional[str] = None
) -> Dict[str, int]:
    """Return covered/total statement and branch counts for a payload, optionally
    excluding files whose path matches ``exclude_pattern`` (e.g. browser
    ``public/js`` assets to obtain a server-source-only scope)."""
    snap = istanbul_payload_to_snapshot(payload, exclude_pattern=exclude_pattern)
    return {
        "covered_lines": sum(1 for v in snap.line_vector if v),
        "total_lines": len(snap.line_vector),
        "covered_branches": sum(1 for v in snap.branch_vector if v),
        "total_branches": len(snap.branch_vector),
    }


def looks_like_istanbul_file_coverage(file_cov: Dict[str, Any]) -> bool:
    return any(key in file_cov for key in ("s", "b", "f", "statementMap", "branchMap", "fnMap"))


def flatten_istanbul_values(values: Any) -> List[Any]:
    if not isinstance(values, list):
        return [values]
    flattened: List[Any] = []
    for value in values:
        if isinstance(value, list):
            flattened.extend(flatten_istanbul_values(value))
        else:
            flattened.append(value)
    return flattened


def coerce_coverage_value_to_bool(value: Any) -> bool:
    try:
        return int(value) != 0
    except Exception:
        return False


def merge_istanbul_payloads(base_payload: Dict[str, Any], new_payload: Dict[str, Any]) -> Dict[str, Any]:
    merged: Dict[str, Any] = {}
    for fname in sorted(set(base_payload.keys()) | set(new_payload.keys())):
        old_file = base_payload.get(fname)
        new_file = new_payload.get(fname)
        if isinstance(old_file, dict) and isinstance(new_file, dict):
            merged[fname] = merge_istanbul_file_coverage(old_file, new_file)
        elif isinstance(new_file, dict):
            merged[fname] = json.loads(json.dumps(new_file))
        elif isinstance(old_file, dict):
            merged[fname] = json.loads(json.dumps(old_file))
    return merged


def merge_istanbul_file_coverage(base_file: Dict[str, Any], new_file: Dict[str, Any]) -> Dict[str, Any]:
    merged = json.loads(json.dumps(base_file))
    for meta_key in ("path", "statementMap", "branchMap", "fnMap"):
        if meta_key not in merged and meta_key in new_file:
            merged[meta_key] = json.loads(json.dumps(new_file[meta_key]))

    merged["s"] = _merge_counter_dict(
        base_file.get("s"),
        new_file.get("s"),
        value_merger=_merge_counter_value,
    )
    merged["f"] = _merge_counter_dict(
        base_file.get("f"),
        new_file.get("f"),
        value_merger=_merge_counter_value,
    )
    merged["b"] = _merge_counter_dict(
        base_file.get("b"),
        new_file.get("b"),
        value_merger=_merge_branch_value,
    )
    return merged


def _merge_counter_dict(base_dict: Any, new_dict: Any, *, value_merger) -> Dict[str, Any]:
    merged: Dict[str, Any] = {}
    base_cov = base_dict if isinstance(base_dict, dict) else {}
    new_cov = new_dict if isinstance(new_dict, dict) else {}
    for key in sorted(set(base_cov.keys()) | set(new_cov.keys()), key=_stable_key):
        if key in base_cov and key in new_cov:
            merged[key] = value_merger(base_cov[key], new_cov[key])
        elif key in new_cov:
            merged[key] = json.loads(json.dumps(new_cov[key]))
        else:
            merged[key] = json.loads(json.dumps(base_cov[key]))
    return merged


def _merge_counter_value(old_value: Any, new_value: Any) -> int:
    try:
        return max(int(old_value), int(new_value))
    except Exception:
        try:
            return int(new_value)
        except Exception:
            try:
                return int(old_value)
            except Exception:
                return 0


def _merge_branch_value(old_value: Any, new_value: Any) -> List[int]:
    old_list = flatten_istanbul_values(old_value)
    new_list = flatten_istanbul_values(new_value)
    size = max(len(old_list), len(new_list))
    merged: List[int] = []
    for index in range(size):
        old_item = old_list[index] if index < len(old_list) else 0
        new_item = new_list[index] if index < len(new_list) else 0
        merged.append(_merge_counter_value(old_item, new_item))
    return merged


def _stable_key(value: Any) -> Any:
    text = str(value)
    return int(text) if text.isdigit() else text
