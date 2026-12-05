# Full production Context-Aware PO evidence

Implementation and reproduction: [runner README](../../../experiments/full_agent_context_po/README.md).

- `raw/`: local aggregate results, statistics, manifests, evidence audit, browser/PO traces and SQL states; all generated files are ignored.
- `shards/`: ignored local disjoint condition collections, all restoring the same SQL snapshot.
- `pilots/`: ignored local development runs, including the ineffective first persistence injection; excluded from confirmatory analysis.
- `validation.json`: ignored local commands and results of focused regression checks.
- The previous component report is retained at `experiments/full_agent_context_po/PREVIOUS_RESULT.md`.

Do not pool pilot/component observations with the full-agent confirmatory trials.
Reproduce the generated evidence with the runner; a fresh checkout contains source and documentation only; all generated outputs stay local.
The comparison uses A=original memory, B=frozen strict PO, C=current Context-Aware PO;
this differs from some older Dropdown experiment group labels.
