try:
    from parallel_launcher import _apply_cli_profile_modules, _feature_flags_for_profile
except ModuleNotFoundError:
    from aiguide_standalone.parallel_launcher import _apply_cli_profile_modules, _feature_flags_for_profile


def test_role_value_cli_profile_enables_expected_feature_flags():
    feature_flags = _feature_flags_for_profile("role-value")

    assert feature_flags["ENABLE_ROLE_VALUE_SWITCHING"] is True
    assert feature_flags["ENABLE_ROLE_CYCLE_EXPLORATION"] is True
    assert feature_flags["ENABLE_STUCK_VIRTUAL_ROLE_TASKS"] is True
    assert feature_flags["ENABLE_WORKFLOW_SUCCESS_REFLECTION"] is True
    assert feature_flags["ENABLE_WORKFLOW_TODO_LEDGER"] is True
    assert feature_flags["ENABLE_FAMILY_LOCAL_EXPLORATION_MODE"] is True


def test_aligned_planning_cli_profile_enables_grounded_task_executor():
    feature_flags = _feature_flags_for_profile("aligned-planning")

    assert feature_flags["ENABLE_ROLE_VALUE_SWITCHING"] is True
    assert feature_flags["ENABLE_TARGETED_OPPORTUNITY_TRIGGER"] is True
    assert feature_flags["TARGETED_OPPORTUNITY_WORKFLOW_GATE"] is True
    assert feature_flags["ENABLE_TARGETED_TASK_FILTER"] is True
    assert feature_flags["TARGETED_REJECT_NAV_TASKS"] is True
    assert feature_flags["ENABLE_TARGETED_LIVE_MICRO_PLANNER"] is True
    assert feature_flags["ENABLE_TARGETED_MICRO_REPAIR"] is True
    assert feature_flags["ENABLE_ACTION_TYPED_GROUNDING"] is True
    assert feature_flags["TARGETED_REJECT_WEAK_GROUNDING"] is True
    assert feature_flags["ENABLE_SUPERVISOR_TOOL"] is False


def test_role_value_cli_profile_applies_module_level_overrides():
    values = _apply_cli_profile_modules(
        "role-value",
        slow_mo=50,
        enable_frontier_priority_policy=False,
        frontier_priority_early_min=15,
        frontier_priority_early_steps=80,
        frontier_priority_stall_steps=6,
        frontier_priority_cooldown_steps=2,
        enable_role_cycle_exploration=False,
        role_cycle_mode="admin_first",
        role_cycle_roles="account",
        role_cycle_min_step=120,
        role_cycle_min_stall_steps=6,
        role_cycle_min_elapsed_seconds=300,
        role_cycle_max_switches=1,
        enable_depth_probe_tool=True,
        enable_verified_probe=True,
        enable_supervisor_tool=True,
        workflow_opportunity_min_stall_steps=2,
        workflow_opportunity_min_elapsed_seconds=60,
        workflow_opportunity_outcome_window_steps=4,
        workflow_opportunity_no_gain_cooldown_steps=40,
    )

    assert values["slow_mo"] == 0
    assert values["enable_frontier_priority_policy"] is True
    assert values["frontier_priority_early_min"] == 30
    assert values["frontier_priority_early_steps"] == 240
    assert values["frontier_priority_stall_steps"] == 4
    assert values["frontier_priority_cooldown_steps"] == 1
    assert values["enable_role_cycle_exploration"] is True
    assert values["role_cycle_mode"] == "stall"
    assert values["role_cycle_roles"] == "account,admin"
    assert values["role_cycle_min_step"] == 80
    assert values["role_cycle_min_stall_steps"] == 5
    assert values["role_cycle_min_elapsed_seconds"] == 180
    assert values["role_cycle_max_switches"] == 0
    assert values["enable_depth_probe_tool"] is False
    assert values["enable_verified_probe"] is False
    assert values["enable_supervisor_tool"] is False
    assert values["workflow_opportunity_min_stall_steps"] == 1
    assert values["workflow_opportunity_min_elapsed_seconds"] == 0
    assert values["workflow_opportunity_outcome_window_steps"] == 3
    assert values["workflow_opportunity_no_gain_cooldown_steps"] == 80
