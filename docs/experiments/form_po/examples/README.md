# Generated form example

`observed-timer.po.json` was generated from a real confirmatory cold run, not
written as a timer recipe. `source-trace.json` retains the observed operation;
`replay-trace.json` changes all three inputs on the same card. The definition's
source_trace_id points to the cold trace. `cold-database.json` independently
records total=3723; `warm-primary-boundary.json` records total=7446 before fallback.
The full native browser ZIP is retained in `../raw/different_values/trial-5/D/`.
The step-by-step manual annotations are in `../manual-review.json`.

The effective interface is `form.submit(data)` with observed keys Hours, Minutes,
and Seconds. The runtime also receives the task, shared explorer and persistence
adapter through production context. The generated schema maps Hours→field_0,
Minutes→field_1 and Seconds→field_2. Every action, including preparation keys,
is derived from the source records. No timer fields or application selectors
appear in the generic Generator.
