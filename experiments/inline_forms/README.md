# Inline form learning on 4gaBoards

Experiment JSON reports, generated definitions, trace projections, provenance
and raw captures remain local and are excluded from Git. Fixed inputs required
by the regression tests are versioned with the tests.

Requires Docker Desktop with its WSL integration, the existing coverage images,
the repository virtual environment and Playwright Chromium. All writes use a
new disposable stack. The port-3200 application is never reset or adopted.

```sh
.venv/bin/python -m experiments.application_exploration.prepare \
  --output /tmp/inline-forms --port 3330 --prefix inline-forms \
  --restore-fixture docs/experiments/application_exploration/raw
.venv/bin/python -m experiments.inline_forms.evaluate /tmp/inline-forms --pairs 5
.venv/bin/python -m experiments.inline_forms.audit /tmp/inline-forms
.venv/bin/python -m experiments.trace_to_po.run_replay /tmp/inline-forms \
  --source source-5 --compiled source-5/po --phase negative-optimistic \
  --workflow list --target-board TARGET_BOARD_ID --fault optimistic-list-ack
.venv/bin/python -m experiments.application_exploration.cleanup /tmp/inline-forms
```

Use a fresh output/prefix and phase names; evidence cannot be overwritten. The
optional historical fixture argument requires the locally retained SQL dump.
Without it the initial fixture and exploration yield can differ. Read the second
seeded board ID from `seed.json`; it is an explicit replay input.

Every source restores the initial database and launches unmodified production
admin/root exploration, with a three-minute / 80-step ceiling, a fresh browser,
empty repository and empty interaction memory. The normal
`application_exploration.run --po` post-run stage collects API/SQL evidence,
qualifies observations, generates definitions and saves them. No separate
analysis command is invoked. Zero candidates and process failures are recorded;
the driver does not retry until success.

Replay uses a fresh process/browser and the source repository, with a different
name and an explicitly selected different board. The list API adapter verifies
source and target board GETs before allowing context binding. The generic
runtime checks the actual exposed form inventory before any fill. It runs the
stored actions through production main.run, PlanTree and Executor. The evaluator
separately checks PostgreSQL parent rows and the new list's ID/name/board against
API readback. Neither driver supplies Playwright workflow actions.

The negative fault intercepts the real outgoing Socket.IO list POST, fabricates
an optimistic acknowledgement, and does not forward the write. A passing
negative has exactly one interception, uncertain PO outcome, no completion,
no fallback and no matching SQL row. Its `independent-verification.json` retains
`verified: false` (no successful reuse), while `negative-verification.json`
records whether the negative behaved as expected.

`audit` checks existing evidence; it does not generate or repair definitions.
Native ElementHandle clicks have no selector in Playwright's native record;
the audit checks a unique contiguous click/fill/click window and separately
checks the instrumented target/owner. Source and replay costs remain separate.
See `docs/experiments/inline_forms/RESULT.md` for all trials and limitations.
