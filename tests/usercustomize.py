"""Fallback test bootstrap when a global ``sitecustomize`` is already present."""

from __future__ import annotations

import os
import sys


_TESTS_DIR = os.path.dirname(__file__)
_PKG_ROOT = os.path.dirname(_TESTS_DIR)
_REPO_ROOT = os.path.dirname(_PKG_ROOT)

for _path in (_PKG_ROOT, _REPO_ROOT):
    if _path and _path not in sys.path:
        sys.path.insert(0, _path)
