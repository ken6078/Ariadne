from __future__ import annotations

import importlib.util
from pathlib import Path


def _load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


ROOT = Path(__file__).resolve().parents[1]
PHPMYADMIN_ADAPTER = _load_module(
    ROOT / "docker" / "phpmyadmin" / "coverage_adapter.py",
    "phpmyadmin_coverage_adapter",
)
FAVEO_ADAPTER = _load_module(
    ROOT / "docker" / "faveo" / "coverage_adapter.py",
    "faveo_coverage_adapter",
)


def _sample_xdebug_payload() -> dict:
    return {
        "/var/www/html/libraries/classes/Test.php": {
            "lines": {"10": 3, "11": 0, "12": 1},
            "functions": {
                "runQuery": {
                    "branches": {
                        "0": {
                            "hit": 1,
                            "out": [1, 2],
                            "out_hit": {"0": 1, "1": 0},
                        },
                        "1": {
                            "hit": 2,
                            "out": [3, 4],
                            "out_hit": [2, 1],
                        },
                    }
                }
            },
        }
    }


def test_phpmyadmin_adapter_converts_xdebug_function_branches_to_istanbul():
    result = PHPMYADMIN_ADAPTER.xdebug_to_istanbul(_sample_xdebug_payload())

    assert "libraries/classes/Test.php" in result
    assert result["libraries/classes/Test.php"]["s"] == {"0": 3, "1": 0, "2": 1}
    assert result["libraries/classes/Test.php"]["b"] == {
        "runQuery:0": [1, 0],
        "runQuery:1": [2, 1],
    }


def test_faveo_adapter_converts_xdebug_function_branches_to_istanbul():
    result = FAVEO_ADAPTER.xdebug_to_istanbul(_sample_xdebug_payload())

    assert "libraries/classes/Test.php" in result
    assert result["libraries/classes/Test.php"]["b"] == {
        "runQuery:0": [1, 0],
        "runQuery:1": [2, 1],
    }
