# Trace PO versus existing CovWebAgent reuse

- [Current findings](../../../RESULT.md): measured results and limits.
- [Architecture inspection](ARCHITECTURE.md): overlap, differences, actual call paths and three-arm definitions.
- [Protocol](DESIGN.md): real-AUT tasks, controls, metric definitions, reproduction and caveats.
- [Evaluation scripts](../../../experiments/po_reuse/): disposable environment coordinator, process-local instrumentation and analysis.
- [Raw evidence](raw/): manifest, task definitions, frozen test database, per-run event logs, PO action traces, coverage counters and completion oracles.
- [Trace annotations](manual-review.json): eight real execution windows reviewed by inspection, with source hashes and explicit review limits.

The earlier TypeAndCommit/DatePicker fixture demonstrations in
`docs/page_objects/` remain implementation evidence only. They are not the real
application comparison and are not pooled into its metrics.
