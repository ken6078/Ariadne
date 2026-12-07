# Ordinary-crawler PO acceptance

Run the existing `main.run()` from an authenticated root page, with no task file,
selectors, workflow recipe, API catalogue, business reader or prelearned repository.
Two declared profiles separate normal DOM observations from optional passive
network observation. Database aggregates are evaluator-only and never become PO
success facts.

```bash
.venv/bin/python -m experiments.crawler_po.run --output /tmp/new-crawler-run --steps 40 --minutes 2
```

Output must be new. A process exit of zero means measurement completed, not that
workflow usefulness passed. Read the per-phase `acceptance` field (or run
`experiments.crawler_po.acceptance.assess` against a phase). Actual workflow
creation, first controlled verification and subsequent natural successful reuse
are required for at least two distinct business functions. The gate groups
observed result collections rather than model names or parameter variations.
Scripted replay and legacy component successes are excluded.

Generated run outputs and local evidence reports are excluded from Git. Preserve
failed attempts locally and inspect the per-function source, validation and reuse
traces before claiming success. Do not add fixture-specific functionality to make
this check pass.
