# Reconstructing the prior 10/20 rebinding result

`RESULT(7).md` is absent from this checkout. The root `RESULT.md` at task start
contains the exact cited 10/20 result. Its original contents are preserved in
`PRIOR_RESULT.md`. The analysis below reconstructs the result from all twenty
retained C runs rather than assuming the report's explanation is complete.
`previous-analysis.json` records each learned/live feature pair, source/replay
trace IDs, action validations, boundary outcome and final SQL evidence.

## Exact rejection and execution boundary

Ten `selector_change` runs all have the same result:

- Closed component features are identical: `root_tag=div`, `trigger_tag=div`,
  label `Move Card To List`, shape `div:`, `svg:`, `title:`, `path:`.
- The opening click executes and validates. The owned portal is open and contains
  exactly one matching requested option. This is an attempted PO replay, but the
  runtime has not yet attempted the option locator's role/name fallback.
- The learned portal is `{tag: div, role: dialog, option_shapes: [div::name]}`.
- The observed portal is `{tag: div, role: dialog, option_shapes:
  [div::name, div:option:name]}`. The other option still has its old shape.
- `compare_features` returns `incompatible`, `rejected_signal=option_shapes`.
  `DropdownRuntime.select_option` raises `SemanticMismatch("Portal semantics
  changed")`. The repository records `failure=semantic_incompatibility`,
  `exception_type=SemanticMismatch`, `dynamic_rebound=false`.
- There is exactly one action in the replay trace: the validated opening click.
  The option click never executes under the PO. The boundary database still
  places Beta in Todo. Subsequent original exploration reaches Done, confirmed
  by the separate Beta PostgreSQL read in all ten runs.

The suffix `:name` in `PROBE` is a constant shape marker. It is emitted even for
an option whose `name` attribute has been removed; it does **not** prove that the
attribute exists. The new shape actually comes from adding `role=option`.
The old policy computes shape multiset differences and allows only passive
`div:`, `span:`, `p:`, `small:` differences. `div:option:name` is outside that set.
It treats an added role as an incompatible interactive shape before the binder
can examine the live option contract.

`persistence=uncertain` at the rejection boundary is a consequence of not moving
the card. It is not the cause of rejection. After fallback, the task outcome can
show `persistence=verified` while retaining the failed replay classification;
using that final record alone would blur the primary boundary.

## Semantic interpretation and uniqueness

The original mutation removes only `name="Done"` and adds `role="option"` and
`aria-label="Done"` to the same real React-owned element. It changes neither the
text, the click handler, the requested list, nor the `aria-controls` relationship.
Adding the selection role makes the intended option semantics explicit; it does
not replace single selection with another interaction such as a checkbox or a
confirmation flow. The learned shape provides no explicit role, so the old
matcher cannot distinguish this enrichment from a changed interactive contract.

The evidence supports unique rebinding in these runs: the open probe reports
`option_matches=1`; the existing owner-scoped exploration binder requires one
expanded control, one portal target and one exact role/name option; and its
selection validates and produces the independently verified database move.
This supports this particular mutation. It does not establish that adding any
role to any element is harmless.

## The other ten opportunities

All ten `equivalent_role_name` runs change the portal role from `dialog` to
`menu`, with the same tag and option shapes. `compare_features` explicitly admits
that container-role pair. Both opening and option clicks validate, the recorded
rebind reason is `equivalent-portal-role`, application readback verifies the move,
and the independent boundary SQL agrees. The condition does not change an option
role or component label.

Thus the denominator is twenty changed-component opportunities: ten successful
portal-role adaptations plus ten selector-drift rejections. There are ten
successful observed **option rebinding** attempts. Saying that all twenty lacked
a unique target, or that only ten PO replays were attempted, would be incorrect.

## What the candidate must establish

An explicit role addition can be safe only with independent live evidence:
unchanged component identity, unique portal ownership, an equivalent observed
option inventory, one requested target, a compatible selection contract, and
validated selection/closing/persistence. Wrappers or formatting must not bypass
these requirements. Missing options, duplicate options, multiple owners, new
interactive roles, no-op handlers and optimistic persistence require separate
negative controls. The v2 experiment tests those boundaries on the real Dropdown.
