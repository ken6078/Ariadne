# Real form generalization evidence

The selected component is the real 4gaBoards timer editing popup: open, enable
editing, prepare and fill three inputs, then Save. It is a multi-operation form,
not a multi-page wizard. No synthetic AUT supplies the generalization evidence.

- [Selection before implementation](SELECTION.md) and [inspection](INSPECTION.md).
- [Frozen protocol](PROTOCOL.md), [architecture](ARCHITECTURE.md), and [runner instructions](../../../experiments/form_po/README.md).
- Generated form results (`RESULT.md`) and the previous Dropdown report (`PREVIOUS_DROPDOWN_RESULT.md`) remain local and are not pooled.
- [Generated PO and real source/replay examples](examples/README.md).
- Generated manual review, implementation isolation, regression validation and statistical records remain local as Git-ignored JSON files.
- Retained `raw/`: manifest, initial SQL snapshot, run records, native browser ZIPs,
  action/operation traces, generated repositories, API readbacks, independent SQL
  states, primary boundaries, audit, rates/intervals, paired statistics and shadow
  ablations. All raw data, generated reports, example traces and pilots remain local per `.gitignore`.

A/B are field-memory and existing per-field step-reuse baselines; C/D generate
form POs with strict/context-aware matching. The production Observer, Planner,
Executor and feedback pipeline runs in every arm. Manual accuracy uses distinct
definition classes and annotated real traces; repeated execution success alone
is not treated as correct PO generation. Broader arbitrary-form discovery,
custom ARIA contracts and opaque compound-executor generation are unvalidated.
