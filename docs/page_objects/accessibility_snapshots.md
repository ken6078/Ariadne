# Live accessibility snapshot parsing

The live form binder reads Playwright's computed accessibility role and name
from `Locator.aria_snapshot()`. Recorded PO labels, DOM titles, visible text and
accessible names are separate evidence. For example, a recorded label `Add List`
can have the canonical identity `add list` while the live accessible name is
`Add list`. The final locator uses the exact live name.

Playwright snapshots are standard YAML. A descriptor can be a scalar or a
single-key mapping with nested children:

```yaml
- main "Board":
  - 'button "Settings: Users"':
    - img
  - button "Add list":
```

`core.live_semantics.parse_accessibility_snapshot` uses PyYAML's safe loader to
remove YAML quoting, then separately JSON-decodes the accessible name inside the
descriptor. It supports unquoted, single-quoted and double-quoted YAML keys,
escaped quotation marks, nested elements, attributes, inline text, and missing
or empty names. Install the runtime dependencies with `requirements.txt`.

The parser returns elements and explicit diagnostics. Top-level sequence items
are independent recovery boundaries, so a malformed item does not prevent
parsing later valid items. Diagnostics retain the source, item start line and
error message. This parser consumes emitted snapshots; it does not implement
Playwright's regex and wildcard assertion templates.

## Binding and abstention

Canonical binding enumerates visible accessible buttons and compares their
computed role and accessible name using the existing semantic identity helper.
It validates page context, local ownership, Board context and enabled capability,
requires exactly one eligible target, constructs an exact live role/name locator,
and pins the selected DOM node before production dispatch.

Every successfully parsed button retains its snapshot and accessibility evidence,
including unrelated controls. If a button's identity cannot be parsed, enumeration
continues so valid candidates remain visible in diagnostics, but authorization
abstains after enumeration. An unreadable candidate could otherwise conceal an
eligible duplicate. Title-only evidence cannot authorize binding.

The parser does not change PO generation, canonical identity, Context-Aware
Matching or Dynamic Rebinding. A detached pinned node cannot redirect an action
to a replacement; a later binding must validate the replacement independently.

## Validation

Run parser and browser binding regressions:

```sh
.venv/bin/python -m pytest tests/test_accessibility_snapshot.py tests/test_task_forms_semantics.py tests/test_semantic_identity.py -q
```

After focused regressions pass, the opt-in production test runs one Add List
Cold/Warm experiment in a fresh evidence directory:

```sh
ABC_PO_LIVE_OUTPUT=RAW_RESULTS/add_list_yaml_fresh \
  .venv/bin/python -m pytest tests/test_add_list_po_retrieval_live.py -q
```

This requires Docker, the test's application/database images and Playwright's
browser installation. It uses disposable resources and does not launch the
full A/B/C smoke. The test requires actual production replay without fallback,
accepted browser actions, another target Board, and independent API/PostgreSQL
verification of exactly one new List. Dynamic Rebinding is required only when
the observed contract needs adaptation; compatible replay does not demonstrate
rebinding execution.

Raw evidence and generated reports remain local under `.gitignore`. Keep test
fixtures, source-integrity specifications, harness configurations and this
maintained documentation in version control.
