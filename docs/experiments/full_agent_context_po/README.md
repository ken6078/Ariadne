# Full production Context-Aware PO evidence

Implementation and reproduction: [runner README](../../../experiments/full_agent_context_po/README.md).

- `shards/`: disjoint randomized condition collections, all restoring the same SQL snapshot.
- `raw/`: combined audited collection, per-run browser/PO traces, SQL states, metrics and statistics.
- `pilots/`: explicitly excluded development runs, including the ineffective first persistence injection.
- `validation.json`: commands and results of focused regression checks.
- The previous component report is retained at `experiments/full_agent_context_po/PREVIOUS_RESULT.md`.

Do not pool pilot/component observations with the full-agent confirmatory trials.
The comparison uses A=original memory, B=frozen strict PO, C=current Context-Aware PO;
this differs from some older Dropdown experiment group labels.
