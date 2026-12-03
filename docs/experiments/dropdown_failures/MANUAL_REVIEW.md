# Evidence review

Reviewer: Codex, the implementing agent. This is an agent-performed review of
actual-state extracts and fault evidence, not an independent human/blinded review.
Native browser trace archive integrity is checked automatically; this record does
not claim that a human watched every browser trace.

The excluded pilot's seven paired conditions were inspected before the full run.
For the full run, compact per-run extracts from the raw fault event files were
read alongside the PostgreSQL seed target IDs, replay-boundary states and final
states. The review separates replay outcomes from recovery outcomes. The full
per-run expected/observed record is [raw/fault-review.csv](raw/fault-review.csv);
individual assertions and raw evidence paths are in
[raw/fault-effect-audit.json](raw/fault-effect-audit.json).

The expected outcomes checked are:

| Fault | Expected state/evidence at primary replay boundary | Expected final state |
| --- | --- | --- |
| Control | Selected Done, closed menu, PostgreSQL Done | Done |
| DOM shape, B | Added span observed; selected Done, closed menu, PostgreSQL Done | Done |
| DOM shape, C | Added span in observed shape; no primary PO replay | Done through fallback |
| Selector role | Role is menu; open, one Done option, unselected; PostgreSQL Todo; B step error / C structural exception | Done through fallback |
| Missing option | Removal recorded; open, zero Done options; unselected; PostgreSQL Todo | Original Todo, no incorrect selection |
| Action failure | Rejected click calls recorded; closed, unselected; PostgreSQL Todo | Done through fallback |
| Postcondition failure | One blocked selection event; browser click succeeds; open, unselected; PostgreSQL Todo; mechanism rejects | Done through fallback |
| Partial failure | Opening succeeds; selection rejection recorded; open with one option, unselected; PostgreSQL Todo | Done through fallback |

Additional checks cover Alpha's cold database transition, Beta remaining untouched
before injection, initially empty learning stores, identical learned plans, healthy
source PO definitions, original-definition quarantine histories and final task
outcomes. The original PO generation and replay source hashes are checked against
the manifest. C quarantines the five attempted-failure strata, leaves controls
unquarantined, and does not quarantine its unattempted shape mismatch.

C's action-failure primary replay records one rejected call; B records four because
it retries through JavaScript and continues its best-effort step plan. Partial
selection failure records one rejected call in C and two in B (trusted plus JS).
These calls are failure evidence, not successful browser interactions.

The implementation does not classify a blocked click as functional success or a
successful fallback as primary reuse. Safe inability to complete the persistent
missing-option task is retained as a task failure. Environmental quarantine is
reported separately from intrinsic definition defect classification.

Final review completed for all **140 full-run records (120 injected-fault records
and 20 controls)**. Review batches covered the first 70 records, records 71–101,
and records 102–140. Every expected state pattern in the table above matched the
actual probe and PostgreSQL extracts. All 140 raw fault-effect audits passed;
there were no unconfirmed injections or unexpected final database outcomes. This
review does not imply reliability on untested fault families.
