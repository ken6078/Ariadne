# Repeated form learning on 4gaBoards

Requires the repository `.venv`, Docker and Playwright Chromium. The setup creates
an isolated disposable application/database; it never adopts the port-3200 stack.

```sh
.venv/bin/python -m experiments.application_exploration.prepare \
  --output /tmp/forms --port 3330 --prefix forms \
  --restore-fixture docs/experiments/application_exploration/raw
.venv/bin/python -m experiments.form_generalization.evaluate /tmp/forms --pairs 5
.venv/bin/python -m experiments.form_generalization.audit /tmp/forms
.venv/bin/python -m experiments.application_exploration.cleanup /tmp/forms
```

Omit `--restore-fixture` if the historical local fixture is unavailable. Fresh IDs
and state-dependent exploration can change the yield. The runner records every
source and replay subprocess result, including missing candidates and failures;
it does not retry until success. Do not reuse output phase names.

Each source is normal production exploration from a board route with the manager
role, a two-minute ceiling and a 15-step ceiling. The exploration runner restores
the initial SQL fixture and uses a fresh browser, repository and memory. Its
existing `--po` flag now automatically runs the post-run learning stage after
collecting final SQL and application API evidence. No browser workflow scripts
or exploration-policy modifications are supplied by this experiment.

Replay labels, field order, parameter placeholders, opener characteristics and
completion routes come from generated definitions. Tasks supply desired data
and the application readback adapter. Production `main.run`, PlanTree and Executor
perform the operation. Fresh browser contexts and distinct resource IDs establish
separate form instances. Board replay uses the source parent project because its
untouched selected-project search is an observed fixed precondition; this is not
a claim of reuse across arbitrarily selected projects. The other seeded project
can be tested as an incompatible context with `run_replay --parent-project ID`.

Complete DOM/native browser captures remain in locally ignored `raw/`. Reviewed
trace projections, generated definitions, API/SQL rows, native-call audits, and
aggregate results are retained in `docs/experiments/form_generalization/`.
