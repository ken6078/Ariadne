# Trace-driven owned-form PO from full exploration

Use the repository `.venv`, local Docker and Playwright Chromium. This creates an
independent disposable 4gaBoards stack. The existing port-3200 stack is untouched.
Start with a fresh output directory and unused container prefix/port. Port + 5
must also be free. Raw traces contain synthetic test values and authentication
state and remain locally ignored; compact reviewed examples are retained in Git.

```sh
.venv/bin/python -m experiments.application_exploration.prepare \
  --output /tmp/trace-po-demo --port 3320 --prefix trace-po-demo \
  --restore-fixture docs/experiments/application_exploration/raw
.venv/bin/python -m experiments.application_exploration.run \
  --output /tmp/trace-po-demo --phase source-final --minutes 1 --steps 20 --po
.venv/bin/python -m experiments.trace_to_po.run_replay /tmp/trace-po-demo \
  --source source-final --compiled source-final/po --phase verified-replay
.venv/bin/python -m experiments.trace_to_po.audit /tmp/trace-po-demo --compiled source-final/po
.venv/bin/python -m experiments.application_exploration.cleanup /tmp/trace-po-demo
```

Without the retained original SQL fixture, omit `--restore-fixture` to create the
same fixture topology with fresh IDs. Exploration is unchanged and budgeted;
its generated values/order are state-dependent. The analyzer reports zero when
no qualifying sequence was observed. Do not seed a scripted source interaction
to force a positive result. Keep failed runs and their configurations.

The first operation comes from normal production exploration, including its
existing direct browser strategy calls. Instrumentation observes those calls;
it does not select them. The automatic post-run bridge compiles enriched captured
observations using `TraceAnalyzer.analyze_observations`, `POGenerator` and
`PORepository`. SQL is supplied as the experiment's independent source oracle.
Generation runs automatically after exploration when `--po` is enabled; no separate analysis command is needed. The ordinary action loop is unchanged.

The second task specifies desired data and an application readback adapter.
`main.run` schedules it through the existing resource-backed form-task path,
PlanTree, Observer, Executor and feedback. The generated definition supplies the
ordered actions. `FormRuntime.submit` binds the form and validates API readback.
There is no hand-written Playwright replay workflow. A post-task SQL read
independently checks the created ID and name. Fallback never earns reuse credit.

Supported source bridge scope: one uniquely owned dialog form, native labelled
text inputs, click-open / fill(s) / click-submit or Enter-submit, complete field inventory, and
independent persistence evidence. Navigation is inferred from a settled observed
URL containing the independently confirmed new resource ID. Unsupported inline,
sensitive, interrupted and ambiguous operations remain in raw
exploration evidence without being promoted to accepted POs.

Tests (unit and browser fixtures, separately from real application evidence):

```sh
.venv/bin/python -m pytest -q tests/test_trace_to_po.py tests/test_form_objects.py \
  tests/test_page_objects.py tests/test_po_context.py tests/test_selector_drift_v2.py \
  tests/test_date_picker_objects.py tests/test_page_objects_browser.py \
  tests/test_dropdown_objects_browser.py tests/test_date_picker_objects_browser.py
```
