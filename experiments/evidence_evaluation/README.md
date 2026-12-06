# Evidence evaluation pilot and prospective protocol

Read [EXPERIMENT_DESIGN.md](../../EXPERIMENT_DESIGN.md) before interpreting results.
This package does not implement a valid original/memory/PO baseline comparison.
It collects generation/replay diagnostics through the existing production paths,
controlled Socket.IO failures, blinded review packets and descriptive statistics.
Core algorithms and production task adapter remain untouched.

Use a new output directory/prefix/port for each study. Commands are documented in
the protocol. The optional `dialog_followup` module selects the earliest observed
generated contract for a workflow before replay. It retains original ambiguous
candidate assignments and writes a separate cohort. It filters the replay copy
of the repository to the assigned definition; the source repository is unchanged.
It must not be used to turn ambiguous original assignments into reported successes.

The strict diagnostic uses the existing `strict=True` form path. It is not a
complete strict-matching/dynamic-rebinding ablation. No no-oracle or dialog-only
results are collected without valid isolated switches. Statistics functions are
available for a future qualified paired dataset; no confirmatory tests are run on
this pilot. Human annotation templates contain nulls, not model-assigned gold.
