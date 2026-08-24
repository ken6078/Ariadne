# scripts/manual/

Standalone demonstration scripts, run by hand. Despite the `test_` prefixes they
are **not** pytest tests — they take no fixtures and assert nothing — which is
why they live here rather than in `tests/`, where pytest would try to collect
them and fail.

| 腳本 | 用途 |
|---|---|
| `test_case_c.py` | Graph-memory 在 TimeOff 請假表單上的示範 |
| `test_p51_login.py` | 對 Faveo 反覆登入，驗證 FormSuccessDetector (P51) |

`rewind_test.py` 留在根目錄，因為 `tests/test_rewind_test.py` 會 `import` 它 ——
它是模組，不是示範腳本。
