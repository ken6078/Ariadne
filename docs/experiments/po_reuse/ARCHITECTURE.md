# Existing reuse and trace-based Page Objects

Inspection target: repository HEAD `0cb6b46a967098d016c21081a3c1302e207ffb37`.
The evaluation manifest records SHA-256 hashes of the inspected implementations
and checks they remain unchanged. Evaluation code lives under
`experiments/po_reuse/`; it does not edit production implementations.

| Mechanism | Selection / representation | Execution and success evidence | Reuse boundary |
|---|---|---|---|
| Original CovWebAgent | `main.run`, default `TaskGraph`, observer/perceptor, state/frontier/coverage feedback, form and widget strategies | `PlaywrightDriver.execute`, direct Playwright calls, `execute_interaction_steps`; task/DOM/API feedback | Existing exploration also has graph, resource, constraint and workflow memories. These are held constant in this study. “Original” means the current checkout with the new PO layer disabled, not a reconstructed historical release. |
| ComponentInteractionMemory | `ComponentSignature(kind, canonical semantic role, tokens)`; exact match or token similarity; one recipe per key | Stores recipe type, confidence, success/failure counts, optional steps. Confidence starts at .72 (.78 for LLM), rises .08 on success, falls .18 on failure; suggestions require >= .45 | Session-local; exact or fuzzy matching; executable step plans generalize to same kind with score floor .9. No trace provenance, persistence or hard quarantine in this class. |
| Form recipes | `_builtin_recipe_for_field`, `_should_infer_interaction_recipe`, `_fill_form_fields` | Native fill/select, type+Enter, Ace, CodeMirror; LLM recipe inference when enabled; values still come from resource/data-selection layers | Built-in select/editor recipes precede memory lookup. `type_enter` can come from memory/LLM. Success accounting in `_fill_form_fields` is weaker than the PO's per-action postconditions: it can remember after a failed special recipe was caught. |
| Learned step plans | `ComponentRecipe.steps`, `validate_step_plan`; `{anchor}` / `{value}` substitution | Executor supports click, await/new-input discovery, type/spawned type, press, blur, wait. Steps are best effort; executor returns success=True even with `step_errors`. Inline/create callers require save requests to remember plans | Existing probes already store reusable multi-action sequences. **Reachability caveat:** `_scan_inline_edit_widget` executes its generic plan and remembers it; it does not consult `memory.suggest`. `_fill_form_fields` reads the suggested recipe type but drops `remembered.steps`, and does not dispatch `step_plan` to `execute_interaction_steps`. Storage/matching support does not establish effective replay at these call sites. |
| TypeAndCommit PO | `TraceAnalyzer`, `POGenerator`, schema, strict structural features and parameter placeholder | Requires adjacent successful validated fill+Enter with stable task/component/page and newly committed visible value. Replays via existing executor and checks each action and final state | Integrated in `_apply_type_enter_recipes`; persistent JSON repository; confidence .95 is a fixed heuristic, not learned accuracy. Match requires >= .9 and feature equality. Replay failure quarantines and returns to original recipe. Only component-local committed-text semantics qualify. |
| DatePicker PO | `DatePickerAnalyzer/Generator/Runtime`; observed ordered calendar actions, ISO date parameter | Closed -> open -> native Year/Month selections -> ISO-labelled gridcell -> closed with selected value; per-action evidence, schema, dynamic semantic binding | Explicit `_apply_date_picker_recipe` callback adapter. Search finds no production exploration caller of that adapter; only the demonstration uses it. Native selects named Year/Month, one local dialog in fieldset/group, and ISO values are required. Portalled/localized/inline calendars and next/previous navigation are unsupported. |

## Overlap and incremental contribution

Both memories generalize across instances, bind new parameters, execute ordered
interactions, maintain success/failure information, and can reduce the need to
rediscover interactions. Parameterized multi-step reuse is already present in
the original memory representation; it is not a new PO-only capability.

The PO layer's concrete additions are persisted per-action evidence and source
trace IDs, a restricted validated schema, before/after postconditions, structural
rebinding, and persistent failure quarantine. Its stricter conditions trade
applicability for stronger local evidence. It does not infer arbitrary widgets,
compose workflows, replace exploration, or add calendar actions to its callback.

Instrumentation coverage matters: `execute` records `fill_many` as one unsupported
command. Direct `page.*` calls and step-plan internals do not become qualifying
low-level PO traces. Flipping flags does not automatically convert existing
Angular date fills, custom dropdowns or inline editors into generated POs.

## Three arms

| Arm | Component memory | Existing deterministic recipes | New PO trace / generation / reuse | Exploration |
|---|---|---|---|---|
| A: original without interaction reuse | `suggest` returns None, remember methods do nothing | Preserved | 0 / 0 / 0 | Same `main.run` |
| B: existing reuse | Original methods | Preserved | 0 / 0 / 0 | Same `main.run` |
| C: proposed additive reuse | Original methods | Preserved | 1 / 1 / 1; empty per-run repository | Same `main.run` |

The A ablation is process-local method instrumentation. It also affects dataclass
default-factory instances, unlike merely replacing an imported class name.
Removing deterministic built-ins or graph/resource memory would change original
exploration and introduce additional confounders. They remain in all arms.
C retains B, so the primary incremental contrast is C minus B; B minus A tests
whether component interaction memory is actually exercised.
