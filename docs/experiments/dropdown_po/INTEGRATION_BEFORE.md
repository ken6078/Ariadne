# Inspection before implementation (2026-12-03)

The previous RESULT.md and docs/experiments/po_reuse/raw/runs.json report nine
real-AUT runs with zero memory hits, generation and replay. Those runs supplied
passive DB oracles, not planner task goals, and stopped after about 60 seconds.

Production entry is main.run -> observer/perception -> TaskGraph/orchestrator ->
strategies/form_ops -> PlaywrightDriver.execute, with existing resource, sitemap
and feedback handling. The dispatcher optionally invokes PageObjectRuntime.

Confirmed call-site problems:

* `_apply_date_picker_recipe` has no production caller. Its explicit callback
  adapter does not make calendars in ordinary exploration eligible.
* `_fill_form_fields` copies remembered recipe_type/source but drops `steps`.
  It never partitions or executes step_plan pairs; its final memory accounting
  can record success after a caught special-recipe failure.
* `_scan_inline_edit_widget` executes the generic recipe directly and only then
  stores it. `_scan_create_actions` has the same missing suggestion lookup.
* `execute_interaction_steps` performs internal page calls and returns success
  even with step_errors. The PO recorder sees neither those individual calls nor
  direct strategy page calls. `fill_many` is one unsupported trace event.
* TraceAnalyzer/POGenerator recognize fill+Enter and the explicit DatePicker
  scope only. No custom dropdown pattern, semantic option parameter or binding
  exists. PO Repository persists and quarantines correctly but is only consulted
  at those narrow adapters. Flags alone cannot expose a new interaction path.
* The original structured Observer exports visible role=option/button/menuitem
  and semantic locators, but no strategy consumes a task-conditioned dropdown
  operation through the PO runtime.
* Real 4gaBoards uses inline localized react-datepicker plus Save, incompatible
  with the DatePicker contract (local dialog, native Year/Month selects,
  ISO-labelled gridcell and commit-on-cell). Extending that contract is outside
  this Dropdown-only change.

Original ComponentInteractionMemory, Observer, Browser Executor, PlanTree,
Sitemap, Resource Pool and coverage feedback must remain in place. The new
strategy must consume observed elements and existing planning goals, dispatch
real actions through execute, retain component/task boundaries and use live
semantic binding; the generator must copy only accepted recorded evidence.
