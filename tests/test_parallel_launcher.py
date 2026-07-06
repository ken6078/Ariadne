import json
import unittest
from unittest import mock
from pathlib import Path
from tempfile import TemporaryDirectory


from aiguide_standalone import parallel_launcher


class TestParallelLauncherEnv(unittest.TestCase):
    def test_benchmark_target_registry_marks_smoke_and_coverage_ready_targets(self):
        self.assertEqual(
            set(parallel_launcher.BENCHMARK_EVALUATION_AUTS),
            {"realworld", "4gaboards", "timeoff", "gadael", "parabank", "agilefant"},
        )
        runnable = [
            name for name, meta in parallel_launcher.BENCHMARK_EVALUATION_AUTS.items()
            if meta.get("runnable_aut") in parallel_launcher.AUTS
        ]
        self.assertEqual(runnable, ["realworld", "4gaboards", "timeoff", "gadael", "parabank", "agilefant"])
        coverage_ready = [
            name for name, meta in parallel_launcher.BENCHMARK_EVALUATION_AUTS.items()
            if meta.get("coverage_ready") and meta.get("runnable_aut") in parallel_launcher.AUTS
        ]
        self.assertEqual(coverage_ready, ["realworld", "4gaboards", "timeoff", "gadael", "parabank", "agilefant"])
        experimental = [
            name for name, meta in parallel_launcher.BENCHMARK_EVALUATION_AUTS.items()
            if meta.get("coverage_experimental") and meta.get("runnable_aut") in parallel_launcher.AUTS
        ]
        self.assertEqual(experimental, [])

    def test_benchmark_candidate_compose_files_are_tracked_with_explicit_readiness(self):
        candidate_names = {"realworld", "4gaboards", "gadael", "parabank", "agilefant"}
        for name in candidate_names:
            with self.subTest(name=name):
                meta = parallel_launcher.BENCHMARK_EVALUATION_AUTS[name]
                compose = meta.get("compose_candidate")
                self.assertTrue(compose)
        self.assertTrue((parallel_launcher.SCRIPT_DIR / compose).exists())
        self.assertTrue(parallel_launcher.BENCHMARK_EVALUATION_AUTS["realworld"].get("coverage_ready"))
        self.assertTrue(parallel_launcher.BENCHMARK_EVALUATION_AUTS["4gaboards"].get("coverage_ready", False))
        self.assertTrue(parallel_launcher.BENCHMARK_EVALUATION_AUTS["gadael"].get("coverage_ready"))
        self.assertTrue(parallel_launcher.BENCHMARK_EVALUATION_AUTS["parabank"].get("coverage_ready"))
        self.assertTrue(parallel_launcher.BENCHMARK_EVALUATION_AUTS["agilefant"].get("coverage_ready"))
        self.assertTrue(parallel_launcher.BENCHMARK_EVALUATION_AUTS["realworld"].get("benchmark_comparable"))
        self.assertTrue(parallel_launcher.BENCHMARK_EVALUATION_AUTS["4gaboards"].get("benchmark_comparable"))
        self.assertTrue(parallel_launcher.BENCHMARK_EVALUATION_AUTS["gadael"].get("benchmark_comparable"))
        self.assertTrue(parallel_launcher.BENCHMARK_EVALUATION_AUTS["parabank"].get("benchmark_comparable"))
        self.assertTrue(parallel_launcher.BENCHMARK_EVALUATION_AUTS["agilefant"].get("benchmark_comparable"))

    def test_benchmark_smoke_targets_are_available_as_launcher_auts(self):
        self.assertIn("realworld", parallel_launcher.AUTS)
        self.assertIn("4gaboards", parallel_launcher.AUTS)
        self.assertIn("gadael", parallel_launcher.AUTS)
        self.assertIn("parabank", parallel_launcher.AUTS)
        self.assertIn("agilefant", parallel_launcher.AUTS)
        self.assertTrue(parallel_launcher.AUTS["realworld"].get("candidate"))
        self.assertTrue(parallel_launcher.AUTS["4gaboards"].get("candidate"))
        self.assertTrue(parallel_launcher.AUTS["gadael"].get("candidate"))
        self.assertTrue(parallel_launcher.AUTS["parabank"].get("candidate"))
        self.assertTrue(parallel_launcher.AUTS["agilefant"].get("candidate"))
        self.assertEqual(parallel_launcher.AUTS["realworld"]["auth_bootstrap"]["script"], "scripts/realworld_auth_bootstrap.sh")
        self.assertEqual(parallel_launcher.AUTS["4gaboards"]["auth_bootstrap"]["script"], "scripts/4gaboards_auth_bootstrap.sh")
        self.assertEqual(parallel_launcher.AUTS["parabank"]["auth_bootstrap"]["script"], "scripts/parabank_auth_bootstrap.sh")
        self.assertEqual(parallel_launcher.AUTS["agilefant"]["auth_bootstrap"]["script"], "scripts/agilefant_auth_bootstrap.sh")
        self.assertTrue(parallel_launcher.AUTS["realworld"].get("coverage_ready"))
        self.assertTrue(parallel_launcher.AUTS["4gaboards"].get("coverage_ready"))
        self.assertTrue(parallel_launcher.AUTS["gadael"].get("coverage_ready"))
        self.assertTrue(parallel_launcher.AUTS["parabank"].get("coverage_ready"))
        self.assertTrue(parallel_launcher.AUTS["agilefant"].get("coverage_ready"))
        self.assertEqual(parallel_launcher.AUTS["realworld"].get("coverage_scope"), "full-app")
        self.assertEqual(parallel_launcher.AUTS["4gaboards"].get("coverage_scope"), "full-app")
        self.assertFalse(parallel_launcher.AUTS["4gaboards"].get("coverage_experimental"))
        self.assertTrue(parallel_launcher.AUTS["4gaboards"].get("benchmark_comparable"))
        self.assertTrue(parallel_launcher.AUTS["realworld"].get("benchmark_comparable"))
        self.assertFalse(parallel_launcher.AUTS["gadael"].get("coverage_experimental"))
        self.assertTrue(parallel_launcher.AUTS["gadael"].get("benchmark_comparable"))
        self.assertFalse(parallel_launcher.AUTS["parabank"].get("coverage_experimental"))
        self.assertTrue(parallel_launcher.AUTS["parabank"].get("benchmark_comparable"))
        self.assertFalse(parallel_launcher.AUTS["agilefant"].get("coverage_experimental"))
        self.assertTrue(parallel_launcher.AUTS["agilefant"].get("benchmark_comparable"))
        self.assertEqual(parallel_launcher.AUTS["realworld"].get("coverage_port"), 3210)
        self.assertEqual(parallel_launcher.AUTS["gadael"].get("coverage_scope"), "full-app")
        self.assertEqual(parallel_launcher.AUTS["4gaboards"].get("coverage_port"), 3205)
        self.assertEqual(parallel_launcher.AUTS["gadael"].get("coverage_port"), 3206)
        self.assertEqual(parallel_launcher.AUTS["parabank"].get("coverage_port"), 3209)
        self.assertEqual(parallel_launcher.AUTS["agilefant"].get("coverage_port"), 3211)
        self.assertEqual(parallel_launcher.AUTS["gadael"].get("image"), "agentoccam/gadael:0.1.4-coverage")
        self.assertEqual(parallel_launcher.AUTS["agilefant"].get("image"), "agentoccam/agilefant:3.5.4-coverage")
        self.assertTrue(parallel_launcher.AUTS["gadael"].get("build_on_start"))

    def test_benchmark_batch_helpers_support_two_at_a_time_iteration(self):
        self.assertEqual(
            parallel_launcher._targeted_testable_auts(),
            ["realworld", "4gaboards", "timeoff", "gadael", "parabank", "agilefant"],
        )
        self.assertEqual(
            parallel_launcher._targeted_testable_auts(include_experimental=False),
            ["realworld", "4gaboards", "timeoff", "gadael", "parabank", "agilefant"],
        )
        self.assertIn("comparable=realworld, 4gaboards, timeoff, gadael, parabank, agilefant", parallel_launcher._targeted_target_status_text())
        self.assertIn("partial=none", parallel_launcher._targeted_target_status_text())
        self.assertEqual(
            parallel_launcher._targeted_batch_groups(batch_size=2),
            [["realworld", "4gaboards"], ["timeoff", "gadael"], ["parabank", "agilefant"]],
        )
        self.assertEqual(
            parallel_launcher._targeted_batch_groups(batch_size=2, include_experimental=False),
            [["realworld", "4gaboards"], ["timeoff", "gadael"], ["parabank", "agilefant"]],
        )

    def test_gadael_compose_uses_fixed_source_instrumentation(self):
        compose = (
            parallel_launcher.SCRIPT_DIR / parallel_launcher.AUTS["gadael"]["compose"]
        ).read_text(encoding="utf-8")
        register = parallel_launcher.SCRIPT_DIR / "docker" / "gadael_source_coverage_register.js"
        dockerfile = parallel_launcher.SCRIPT_DIR / "docker" / "gadael" / "Dockerfile"
        self.assertTrue(register.exists())
        self.assertIn("application_version", register.read_text(encoding="utf-8"))
        self.assertTrue(dockerfile.exists())
        self.assertIn("gadael-${GADAEL_VERSION}.tgz", dockerfile.read_text(encoding="utf-8"))
        self.assertIn("GADAEL_VERSION=0.1.4", dockerfile.read_text(encoding="utf-8"))
        self.assertIn("dockerfile: gadael/Dockerfile", compose)
        self.assertIn("agentoccam/gadael:0.1.4-coverage", compose)
        self.assertIn("gadael_source_coverage_register.js", compose)
        self.assertIn("SOURCE_COVERAGE_INCLUDE=", compose)
        self.assertIn("CALLBACK_URL=http://localhost:3201", compose)
        self.assertIn("APP_LANGUAGE=en", compose)
        self.assertIn("POSTPONE=true", compose)
        self.assertIn("mailhog/mailhog:v1.0.1", compose)
        self.assertIn("MAIL_HOST=mail", compose)
        self.assertIn("MAIL_PORT=1025", compose)
        self.assertNotIn("node_v8_coverage_register.js", compose)

    def test_4gaboards_dockerfile_serves_built_assets_from_public_root(self):
        dockerfile = (
            parallel_launcher.SCRIPT_DIR / "docker" / "4gaboards" / "Dockerfile"
        ).read_text(encoding="utf-8")
        self.assertIn("cp -a /app/client/build/. /app/server/public/", dockerfile)
        self.assertNotIn("cp -a /app/client/build/. /app/server/public/build/", dockerfile)

    def test_make_common_env_headed(self):
        env = parallel_launcher._make_common_env(
            rule_min=120,
            planning_min=60,
            deep_min=30,
            max_steps=3000,
            headed=True,
            enable_seed_urls=False,
            enable_similarity_route_throttling=False,
            enable_preseed=False,
            slow_mo=300,
        )
        self.assertEqual(env["TIMEOUT_MIN"], "210")
        self.assertEqual(env["PRE_DEEP_LOGIC_SECONDS"], "3600")
        self.assertEqual(env["DEEP_AUDIT_SECONDS"], "1800")
        self.assertEqual(env["HEADED_MODE"], "1")
        self.assertEqual(env["PLAYWRIGHT_HEADLESS"], "0")
        self.assertEqual(env["ENABLE_SEED_URLS"], "0")
        self.assertEqual(env["ENABLE_KNOWLEDGE_PERSISTENCE"], "0")
        self.assertEqual(env["ENABLE_SIMILARITY_ROUTE_THROTTLING"], "0")
        self.assertEqual(env["ENABLE_ACTIONABILITY_AWARE_EXPLORATION"], "1")
        self.assertEqual(env["ENABLE_FAMILY_LOCAL_EXPLORATION_MODE"], "1")
        self.assertEqual(env["ENABLE_PERIODIC_FAMILY_AUDIT"], "1")
        self.assertEqual(env["ENABLE_ADAPTIVE_EXPLORATION_PROFILE"], "1")
        self.assertEqual(env["ENABLE_FRONTIER_PRIORITY_POLICY"], "0")
        self.assertEqual(env["FRONTIER_PRIORITY_EARLY_SECONDS"], "900")
        self.assertEqual(env["FRONTIER_PRIORITY_STALL_STEPS"], "6")
        self.assertEqual(env["ENABLE_STUCK_FORM_SUBMIT_GUARD"], "1")
        self.assertEqual(env["ENABLE_LARGE_FORM_SUBMIT_FIRST"], "1")
        self.assertEqual(env["DEPTH_PROBE_GATE_MODE"], "score_and_stall")
        self.assertEqual(env["DEPTH_PROBE_FAILED_COOLDOWN_STEPS"], "120")
        self.assertEqual(env["ENABLE_VERIFIED_PROBE"], "0")
        self.assertEqual(env["VERIFIED_PROBE_BUDGET_SECONDS"], "60")
        self.assertEqual(env["ENABLE_PRESEED"], "0")
        self.assertEqual(env["LLM_MODEL"], "gpt-4o")

    def test_make_common_env_headless_with_seed(self):
        env = parallel_launcher._make_common_env(
            rule_min=10,
            planning_min=5,
            deep_min=2,
            max_steps=100,
            headed=False,
            enable_seed_urls=True,
            enable_similarity_route_throttling=True,
            enable_preseed=True,
            slow_mo=0,
        )
        self.assertEqual(env["TIMEOUT_MIN"], "17")
        self.assertEqual(env["MAX_STEPS"], "100")
        self.assertEqual(env["HEADED_MODE"], "0")
        self.assertEqual(env["PLAYWRIGHT_HEADLESS"], "1")
        self.assertEqual(env["ENABLE_SEED_URLS"], "1")
        self.assertEqual(env["ENABLE_KNOWLEDGE_PERSISTENCE"], "0")
        self.assertEqual(env["ENABLE_SIMILARITY_ROUTE_THROTTLING"], "1")
        self.assertEqual(env["ENABLE_ACTIONABILITY_AWARE_EXPLORATION"], "1")
        self.assertEqual(env["ENABLE_FAMILY_LOCAL_EXPLORATION_MODE"], "1")
        self.assertEqual(env["ENABLE_PERIODIC_FAMILY_AUDIT"], "1")
        self.assertEqual(env["ENABLE_ADAPTIVE_EXPLORATION_PROFILE"], "1")
        self.assertEqual(env["ENABLE_STUCK_FORM_SUBMIT_GUARD"], "1")
        self.assertEqual(env["ENABLE_LARGE_FORM_SUBMIT_FIRST"], "1")
        self.assertEqual(env["ENABLE_PRESEED"], "1")
        self.assertEqual(env["LLM_MODEL"], "gpt-4o")

    def test_build_gui_parallel_env_sets_whitebox_endpoint_for_comparable_4gaboards(self):
        feature_flags = {
            env_var: default for env_var, _label, default in parallel_launcher.GUI_FEATURES
        }

        env = parallel_launcher._build_gui_parallel_env(
            aut_name="4gaboards",
            feature_flags=feature_flags,
            rule_min=1,
            planning_min=0,
            deep_min=0,
            max_steps=20,
            slow_mo=0,
        )

        self.assertEqual(env["ISTANBUL_COVERAGE_URL"], "http://localhost:3205")
        self.assertEqual(env["AUT_COVERAGE_EXPERIMENTAL"], "0")
        self.assertEqual(env["DISABLE_AUTO_COVERAGE_DETECTION"], "0")
        self.assertTrue(env["AUT_COMPOSE_FILE"].endswith("docker/temac_candidates/4gaboards_candidate_3200.yml"))
        self.assertEqual(env["AUT_COMPOSE_PROJECT_NAME"], "agentoccam_parallel_4gaboards")
        self.assertEqual(env["AUT_BUILD_ON_START"], "0")

    def test_build_gui_parallel_env_marks_gadael_for_compose_build_on_start(self):
        feature_flags = {
            env_var: default for env_var, _label, default in parallel_launcher.GUI_FEATURES
        }

        env = parallel_launcher._build_gui_parallel_env(
            aut_name="gadael",
            feature_flags=feature_flags,
            rule_min=1,
            planning_min=0,
            deep_min=0,
            max_steps=20,
            slow_mo=0,
        )

        self.assertTrue(env["AUT_COMPOSE_FILE"].endswith("docker/temac_candidates/gadael_candidate_3201.yml"))
        self.assertEqual(env["AUT_COMPOSE_PROJECT_NAME"], "agentoccam_parallel_gadael")
        self.assertEqual(env["AUT_BUILD_ON_START"], "1")

    def test_gadael_role_value_env_enables_memory_safety_defaults(self):
        feature_flags = {
            env_var: default for env_var, _label, default in parallel_launcher.GUI_FEATURES
        }
        feature_flags.update(parallel_launcher.GUI_PRESETS["role-value"])

        env = parallel_launcher._build_gui_parallel_env(
            aut_name="gadael",
            feature_flags=feature_flags,
            rule_min=30,
            planning_min=30,
            deep_min=0,
            max_steps=3000,
            slow_mo=0,
            enable_role_cycle_exploration=True,
            role_cycle_mode="stall",
            role_cycle_roles="account,admin",
            role_cycle_min_step=80,
            role_cycle_min_stall_steps=5,
            role_cycle_min_elapsed_seconds=300,
            role_cycle_max_switches=0,
        )

        self.assertEqual(env["CAPTURE_STEP_SCREENSHOTS"], "0")
        self.assertEqual(env["OBSERVE_NETWORKIDLE_TIMEOUT_MS"], "1200")
        self.assertEqual(env["OBSERVE_DOMCONTENTLOADED_TIMEOUT_MS"], "1200")
        self.assertEqual(env["ENABLE_MEMORY_GUARD"], "1")
        self.assertEqual(env["MEMORY_GUARD_TREE_RSS_MB"], "2600")
        self.assertEqual(env["MEMORY_GUARD_HARD_TREE_RSS_MB"], "3200")
        self.assertEqual(env["MEMORY_GUARD_MIN_ELAPSED_SECONDS"], "300")
        self.assertEqual(env["MEMORY_GUARD_CHECK_EVERY_STEPS"], "2")
        self.assertEqual(env["MEMORY_GUARD_REBUILD_COOLDOWN_STEPS"], "10")
        self.assertEqual(env["MEMORY_GUARD_MAX_REBUILDS"], "3")
        self.assertEqual(env["HISTORY_TRIM_EVERY_STEPS"], "2")

    def test_detect_profile_from_feature_flags(self):
        feature_flags = {
            env_var: default for env_var, _label, default in parallel_launcher.GUI_FEATURES
        }
        feature_flags["ENABLE_DEEP_AUDIT"] = True
        self.assertEqual(
            parallel_launcher._detect_profile_from_feature_flags(feature_flags),
            "full+audit",
        )

    def test_guided_comparison_presets_are_available(self):
        self.assertIn("dom-baseline", parallel_launcher.GUI_PRESETS)
        self.assertIn("guided-lite", parallel_launcher.GUI_PRESETS)
        self.assertIn("logic-template", parallel_launcher.GUI_PRESETS)
        self.assertIn("reflective-workflow", parallel_launcher.GUI_PRESETS)
        self.assertIn("role-value", parallel_launcher.GUI_PRESETS)
        self.assertIn("aligned-planning", parallel_launcher.GUI_PRESETS)
        self.assertIn("online-attention", parallel_launcher.GUI_PRESETS)
        self.assertIn("guided-heavy", parallel_launcher.GUI_PRESETS)
        self.assertEqual(
            parallel_launcher.KEY_ABLATION_PRESETS,
            (
                "dom-baseline",
                "guided-lite",
                "logic-template",
                "reflective-workflow",
                "role-value",
                "aligned-planning",
                "online-attention",
                "full-llm",
            ),
        )
        feature_names = {env_var for env_var, _label, _default in parallel_launcher.GUI_FEATURES}
        self.assertIn("ENABLE_WIDGET_INTERACTION_TEACHER", feature_names)
        self.assertIn("ENABLE_BDD_WORKFLOW_PLANNER", feature_names)
        self.assertIn("ENABLE_LOGIC_SENSING_TEMPLATES", feature_names)
        self.assertIn("ENABLE_LOGIC_SENSING_LLM_ESCALATION", feature_names)
        self.assertIn("ENABLE_WORKFLOW_SUCCESS_REFLECTION", feature_names)
        self.assertIn("ENABLE_WORKFLOW_TODO_LEDGER", feature_names)
        self.assertIn("ENABLE_ROLE_VALUE_SWITCHING", feature_names)

    def test_role_value_key_ablation_gui_overrides_use_current_sequential_budget(self):
        overrides = parallel_launcher._key_ablation_gui_overrides("role-value")

        self.assertEqual(overrides["rule_min"], 20)
        self.assertEqual(overrides["planning_min"], 20)
        self.assertEqual(overrides["deep_min"], 0)
        self.assertEqual(overrides["max_steps"], 99997)
        self.assertEqual(overrides["refresh_sec"], 5)
        self.assertEqual(overrides["slow_mo"], 0)
        self.assertEqual(overrides["launch_mode"], "sequential")
        self.assertEqual(overrides["llm_model"], parallel_launcher.DEFAULT_LLM_MODEL)
        self.assertTrue(overrides["stop_existing"])

    def test_online_attention_key_ablation_gui_overrides_use_single_phase_hour(self):
        overrides = parallel_launcher._key_ablation_gui_overrides("online-attention")

        self.assertEqual(overrides["rule_min"], 60)
        self.assertEqual(overrides["planning_min"], 0)
        self.assertEqual(overrides["deep_min"], 0)
        self.assertEqual(overrides["launch_mode"], "sequential")

    def test_guided_lite_env_enables_cheap_structural_guidance(self):
        feature_flags = {
            env_var: default for env_var, _label, default in parallel_launcher.GUI_FEATURES
        }
        feature_flags.update(parallel_launcher.GUI_PRESETS["guided-lite"])

        env = parallel_launcher._build_gui_parallel_env(
            aut_name="gadael",
            feature_flags=feature_flags,
            rule_min=30,
            planning_min=0,
            deep_min=0,
            max_steps=1000,
            slow_mo=0,
            workflow_opportunity_min_stall_steps=1,
            workflow_opportunity_min_elapsed_seconds=0,
            workflow_opportunity_outcome_window_steps=3,
            workflow_opportunity_no_gain_cooldown_steps=80,
            frontier_priority_early_min=30,
            frontier_priority_early_steps=240,
            frontier_priority_stall_steps=4,
            frontier_priority_cooldown_steps=1,
        )

        self.assertEqual(env["ENABLE_STRUCTURED_OBSERVER"], "1")
        self.assertEqual(env["ENABLE_GRAPH_PLAN_CONTEXT"], "1")
        self.assertEqual(env["ENABLE_WIDGET_INTERACTION_TEACHER"], "1")
        self.assertEqual(env["ENABLE_WORKFLOW_OPPORTUNITY_ACTIONS"], "1")
        self.assertEqual(env["ENABLE_BDD_WORKFLOW_PLANNER"], "1")
        self.assertEqual(env["ENABLE_LOGIC_SENSING_TEMPLATES"], "1")
        self.assertEqual(env["ENABLE_LOGIC_SENSING_LLM_ESCALATION"], "0")
        self.assertEqual(env["ENABLE_WORKFLOW_SUCCESS_REFLECTION"], "1")
        self.assertEqual(env["ENABLE_WORKFLOW_TODO_LEDGER"], "1")
        self.assertEqual(env["ENABLE_ROLE_VALUE_SWITCHING"], "0")
        self.assertEqual(env["ENABLE_FAMILY_LOCAL_EXPLORATION_MODE"], "0")
        self.assertEqual(env["ENABLE_PERIODIC_FAMILY_AUDIT"], "0")
        self.assertEqual(env["ENABLE_TARGETED_OPPORTUNITY_TRIGGER"], "0")
        self.assertEqual(env["ENABLE_SUPERVISOR_TOOL"], "0")
        self.assertEqual(env["LLM_FILL"], "0")
        self.assertEqual(env["WORKFLOW_OPPORTUNITY_MIN_STALL_STEPS"], "1")
        self.assertEqual(env["FRONTIER_PRIORITY_EARLY_STEPS"], "240")

    def test_dom_baseline_env_disables_guidance_stack(self):
        feature_flags = {
            env_var: default for env_var, _label, default in parallel_launcher.GUI_FEATURES
        }
        feature_flags.update(parallel_launcher.GUI_PRESETS["dom-baseline"])

        env = parallel_launcher._build_gui_parallel_env(
            aut_name="gadael",
            feature_flags=feature_flags,
            rule_min=30,
            planning_min=0,
            deep_min=0,
            max_steps=1000,
            slow_mo=0,
        )

        self.assertEqual(env["ENABLE_STRUCTURED_OBSERVER"], "0")
        self.assertEqual(env["ENABLE_GRAPH_PLAN_CONTEXT"], "0")
        self.assertEqual(env["ENABLE_WIDGET_INTERACTION_TEACHER"], "0")
        self.assertEqual(env["ENABLE_WORKFLOW_OPPORTUNITY_ACTIONS"], "0")
        self.assertEqual(env["ENABLE_BDD_WORKFLOW_PLANNER"], "0")
        self.assertEqual(env["ENABLE_LOGIC_SENSING_TEMPLATES"], "0")
        self.assertEqual(env["ENABLE_LOGIC_SENSING_LLM_ESCALATION"], "0")
        self.assertEqual(env["ENABLE_WORKFLOW_SUCCESS_REFLECTION"], "0")
        self.assertEqual(env["ENABLE_WORKFLOW_TODO_LEDGER"], "0")
        self.assertEqual(env["ENABLE_ROLE_VALUE_SWITCHING"], "0")
        self.assertEqual(env["ENABLE_TARGETED_OPPORTUNITY_TRIGGER"], "0")
        self.assertEqual(env["ENABLE_SUPERVISOR_TOOL"], "0")
        self.assertEqual(env["LLM_CLASSIFY"], "0")
        self.assertEqual(env["LLM_FILL"], "0")

    def test_role_value_preset_enables_reflection_and_role_value_ablation(self):
        feature_flags = {
            env_var: default for env_var, _label, default in parallel_launcher.GUI_FEATURES
        }
        feature_flags.update(parallel_launcher.GUI_PRESETS["role-value"])

        self.assertEqual(
            parallel_launcher._detect_profile_from_feature_flags(feature_flags),
            "role-value",
        )
        env = parallel_launcher._build_gui_parallel_env(
            aut_name="gadael",
            feature_flags=feature_flags,
            rule_min=30,
            planning_min=0,
            deep_min=0,
            max_steps=1000,
            slow_mo=0,
        )

        self.assertEqual(env["ENABLE_WIDGET_INTERACTION_TEACHER"], "0")
        self.assertEqual(env["ENABLE_BDD_WORKFLOW_PLANNER"], "1")
        self.assertEqual(env["ENABLE_LOGIC_SENSING_TEMPLATES"], "1")
        self.assertEqual(env["ENABLE_WORKFLOW_SUCCESS_REFLECTION"], "1")
        self.assertEqual(env["ENABLE_WORKFLOW_TODO_LEDGER"], "1")
        self.assertEqual(env["ENABLE_ROLE_VALUE_SWITCHING"], "1")
        self.assertEqual(env["ENABLE_FAMILY_LOCAL_EXPLORATION_MODE"], "1")
        self.assertEqual(env["ROLE_BLOCKED_FRONTIER_SWITCH_MIN"], "5")
        self.assertEqual(env["ROLE_CYCLE_MIN_ELAPSED_SECONDS"], "300")
        self.assertEqual(env["ROLE_CYCLE_MIN_DWELL_STEPS"], "35")
        self.assertEqual(env["BDD_WORKFLOW_NO_GAIN_COOLDOWN_STEPS"], "120")
        self.assertEqual(env["WORKFLOW_OPPORTUNITY_NO_GAIN_COOLDOWN_STEPS"], "120")
        self.assertEqual(env["STUCK_VIRTUAL_ROLE_WINDOW_MIN_ELAPSED_SECONDS"], "720")
        self.assertEqual(env["STUCK_VIRTUAL_ROLE_WINDOW_MIN_STALL_STEPS"], "6")
        self.assertEqual(env["STUCK_VIRTUAL_ROLE_WINDOW_BUDGET_SECONDS"], "180")
        self.assertEqual(env["STUCK_VIRTUAL_ROLE_WINDOW_STOP_ON_NO_GAIN"], "1")

    def test_build_run_spec_uses_compose_then_run_aiguide_for_custom_supported_aut(self):
        feature_flags = {
            env_var: default for env_var, _label, default in parallel_launcher.GUI_FEATURES
        }
        feature_flags["ENABLE_DEEP_AUDIT"] = False
        feature_flags["ENABLE_SEED_URLS"] = False
        feature_flags["ENABLE_PRESEED"] = False
        feature_flags["ENABLE_TARGETED_OPPORTUNITY_TRIGGER"] = True
        feature_flags["HEADED_MODE"] = True
        env = parallel_launcher._build_gui_parallel_env(
            aut_name="nodebb",
            feature_flags=feature_flags,
            rule_min=120,
            planning_min=60,
            deep_min=30,
            max_steps=3000,
            slow_mo=300,
            llm_model="gpt-4o",
        )
        spec = parallel_launcher._build_run_spec_for_aut(
            aut_name="nodebb",
            env=env,
            profile="custom",
        )
        self.assertEqual(spec["cmd"][0:2], ["bash", "-c"])
        self.assertIn("docker compose -p", spec["cmd"][2])
        self.assertIn("down -v --remove-orphans", spec["cmd"][2])
        self.assertIn("docker compose -p agentoccam_parallel_nodebb -f", spec["cmd"][2])
        self.assertIn("nodebb_with_coverage_4567.yml", spec["cmd"][2])
        self.assertIn("bash run_aiguide_python.sh", spec["cmd"][2])
        self.assertEqual(env["ENABLE_PRE_DEEP_LOGIC"], "1")
        self.assertEqual(env["PLAYWRIGHT_HEADLESS"], "0")
        self.assertEqual(env["ENABLE_PRESEED"], "0")
        self.assertEqual(env["DEPTH_PROBE_GATE_MODE"], "score_and_stall")
        self.assertEqual(env["DEPTH_PROBE_FAILED_COOLDOWN_STEPS"], "120")
        self.assertEqual(env["ENABLE_VERIFIED_PROBE"], "0")
        self.assertEqual(env["VERIFIED_PROBE_MICRO_DEEP_SECONDS"], "180")
        self.assertEqual(env["ENABLE_TARGETED_OPPORTUNITY_TRIGGER"], "1")
        self.assertEqual(env["AUT_ROOT_URL"], "http://localhost:4567/")
        self.assertEqual(env["AUT_HEALTHCHECK_URL"], "http://localhost:4567")
        self.assertEqual(env["AUT_STARTUP_TIMEOUT_SEC"], "300")
        self.assertEqual(env["LLM_MODEL"], "gpt-4o")

    def test_build_run_spec_for_realworld_uses_direct_runner(self):
        feature_flags = {
            env_var: default for env_var, _label, default in parallel_launcher.GUI_FEATURES
        }
        env = parallel_launcher._build_gui_parallel_env(
            aut_name="realworld",
            feature_flags=feature_flags,
            rule_min=2,
            planning_min=1,
            deep_min=0,
            max_steps=50,
            slow_mo=0,
        )
        spec = parallel_launcher._build_run_spec_for_aut(
            aut_name="realworld",
            env=env,
            profile="role-value",
        )
        self.assertEqual(spec["cmd"][0:2], ["bash", "-c"])
        self.assertIn("realworld_candidate_3203.yml", spec["cmd"][2])
        self.assertIn("down -v --remove-orphans", spec["cmd"][2])
        self.assertIn("docker compose -p agentoccam_parallel_realworld -f", spec["cmd"][2])
        self.assertIn("bash run_aiguide_python.sh", spec["cmd"][2])
        self.assertNotIn("bash run_ablation.sh realworld", spec["cmd"][2])
        self.assertEqual(env["AUT_ROOT_URL"], "http://localhost:3203/signin")
        self.assertEqual(env["AUT_HEALTHCHECK_URL"], "http://localhost:3203")

    def test_build_run_spec_for_ablation_aut_uses_single_runner_path(self):
        feature_flags = {
            env_var: default for env_var, _label, default in parallel_launcher.GUI_FEATURES
        }
        env = parallel_launcher._build_gui_parallel_env(
            aut_name="gadael",
            feature_flags=feature_flags,
            rule_min=1,
            planning_min=0,
            deep_min=0,
            max_steps=20,
            slow_mo=0,
        )
        spec = parallel_launcher._build_run_spec_for_aut(
            aut_name="gadael",
            env=env,
            profile="role-value",
        )
        self.assertEqual(spec["cmd"][0:2], ["bash", "-c"])
        self.assertEqual(
            spec["cmd"][2],
            f"cd {parallel_launcher.SCRIPT_DIR} && bash run_ablation.sh gadael role-value",
        )
        self.assertNotIn("docker compose -p agentoccam_parallel_gadael -f", spec["cmd"][2])
        self.assertNotIn("gadael_auth_bootstrap.sh", spec["cmd"][2])
        self.assertNotIn("gadael_domain_bootstrap.py", spec["cmd"][2])

    def test_gui_env_exposes_widget_teacher_toggle(self):
        feature_flags = {
            env_var: default for env_var, _label, default in parallel_launcher.GUI_FEATURES
        }
        self.assertIn("ENABLE_WIDGET_INTERACTION_TEACHER", feature_flags)
        self.assertFalse(feature_flags["ENABLE_WIDGET_INTERACTION_TEACHER"])
        feature_flags["ENABLE_WIDGET_INTERACTION_TEACHER"] = True

        env = parallel_launcher._build_gui_parallel_env(
            aut_name="gadael",
            feature_flags=feature_flags,
            rule_min=30,
            planning_min=0,
            deep_min=0,
            max_steps=100,
            slow_mo=0,
        )

        self.assertEqual(env["ENABLE_WIDGET_INTERACTION_TEACHER"], "1")

    def test_gui_env_allows_lower_cost_model_override_for_non_comparison_smoke(self):
        feature_flags = {
            env_var: default for env_var, _label, default in parallel_launcher.GUI_FEATURES
        }
        env = parallel_launcher._build_gui_parallel_env(
            aut_name="timeoff",
            feature_flags=feature_flags,
            rule_min=1,
            planning_min=0,
            deep_min=0,
            max_steps=20,
            slow_mo=0,
            llm_model="gpt-4o-mini",
        )
        self.assertEqual(env["LLM_MODEL"], "gpt-4o-mini")

    def test_aligned_planning_preset_adds_only_grounded_task_execution(self):
        feature_flags = {
            env_var: default for env_var, _label, default in parallel_launcher.GUI_FEATURES
        }
        feature_flags.update(parallel_launcher.GUI_PRESETS["aligned-planning"])

        self.assertEqual(
            parallel_launcher._detect_profile_from_feature_flags(feature_flags),
            "aligned-planning",
        )
        env = parallel_launcher._build_gui_parallel_env(
            aut_name="timeoff",
            feature_flags=feature_flags,
            rule_min=30,
            planning_min=30,
            deep_min=0,
            max_steps=3000,
            slow_mo=0,
        )

        self.assertEqual(env["ENABLE_ROLE_VALUE_SWITCHING"], "1")
        self.assertEqual(env["ENABLE_TARGETED_OPPORTUNITY_TRIGGER"], "1")
        self.assertEqual(env["TARGETED_OPPORTUNITY_WORKFLOW_GATE"], "1")
        self.assertEqual(env["ENABLE_TARGETED_TASK_FILTER"], "1")
        self.assertEqual(env["TARGETED_REJECT_NAV_TASKS"], "1")
        self.assertEqual(env["ENABLE_TARGETED_LIVE_MICRO_PLANNER"], "1")
        self.assertEqual(env["ENABLE_TARGETED_MICRO_REPAIR"], "1")
        self.assertEqual(env["ENABLE_ACTION_TYPED_GROUNDING"], "1")
        self.assertEqual(env["TARGETED_REJECT_WEAK_GROUNDING"], "1")
        self.assertEqual(env["ENABLE_VERIFIED_PROBE"], "0")
        self.assertEqual(env["ENABLE_SUPERVISOR_TOOL"], "0")

    def test_benchmark_model_default_is_preserved_through_ablation_runner(self):
        from aiguide_standalone import launcher

        self.assertEqual(launcher.ALWAYS_ON["LLM_MODEL"], "gpt-4o")
        script = (parallel_launcher.SCRIPT_DIR / "run_ablation.sh").read_text(
            encoding="utf-8"
        )
        self.assertIn('export LLM_MODEL="${LLM_MODEL:-gpt-4o}"', script)
        self.assertNotIn("export LLM_MODEL=gpt-4o-mini", script)

    def test_guided_comparison_presets_are_supported_by_ablation_runner(self):
        script = (parallel_launcher.SCRIPT_DIR / "run_ablation.sh").read_text(
            encoding="utf-8"
        )
        self.assertIn("profile: dom-baseline | guided-lite | logic-template | reflective-workflow | role-value | aligned-planning | state-transition | resource-chain | guided-heavy", script)
        self.assertIn("ENABLE_BDD_WORKFLOW_PLANNER", script)
        for profile in ("dom-baseline", "guided-lite", "logic-template", "reflective-workflow", "role-value", "aligned-planning", "state-transition", "resource-chain", "guided-heavy"):
            with self.subTest(profile=profile):
                self.assertIn(profile, script)
                self.assertIn(profile, script)
        self.assertIn('TARGETED_MICRO_MAX_STEPS="${TARGETED_MICRO_MAX_STEPS:-6}"', script)
        self.assertIn('TARGETED_MICRO_REPAIR_ATTEMPTS="${TARGETED_MICRO_REPAIR_ATTEMPTS:-1}"', script)
        self.assertIn("export TARGETED_OPPORTUNITY_TIMED_FALLBACK=1", script)
        self.assertIn("export LLM_PLANNING=1", script)

    def test_ablation_runner_reuses_existing_aut_startup(self):
        ablation_script = (parallel_launcher.SCRIPT_DIR / "run_ablation.sh").read_text(
            encoding="utf-8"
        )
        python_runner_script = (parallel_launcher.SCRIPT_DIR / "run_aiguide_python.sh").read_text(
            encoding="utf-8"
        )
        self.assertIn("export SKIP_AUT_STARTUP=1", ablation_script)
        self.assertIn('if [ "${SKIP_AUT_STARTUP}" = "1" ]; then', python_runner_script)
        self.assertIn("Skipping AUT startup; reusing running service", python_runner_script)
        self.assertIn("_docker_compose_force_down", python_runner_script)

    def test_python_runner_prunes_docker_cache_when_aut_switches(self):
        python_runner_script = (parallel_launcher.SCRIPT_DIR / "run_aiguide_python.sh").read_text(
            encoding="utf-8"
        )
        self.assertIn('AUTO_DOCKER_CACHE_PRUNE_ON_AUT_SWITCH="${AUTO_DOCKER_CACHE_PRUNE_ON_AUT_SWITCH:-1}"', python_runner_script)
        self.assertIn('DOCKER_AUT_SWITCH_STATE_FILE="${DOCKER_AUT_SWITCH_STATE_FILE:-${script_dir}/.last_started_aut}"', python_runner_script)
        self.assertIn("_maybe_prune_docker_cache_for_aut_switch", python_runner_script)
        self.assertIn('Detected AUT switch (${previous_aut} -> ${AUT_NAME}); pruning Docker cache before startup', python_runner_script)
        self.assertIn("docker builder prune -af", python_runner_script)
        self.assertIn("docker image prune -f", python_runner_script)

    def test_gadael_gui_env_prefers_login_bootstrap_and_probe_ablation(self):
        feature_flags = {
            env_var: default for env_var, _label, default in parallel_launcher.GUI_FEATURES
        }
        env = parallel_launcher._build_gui_parallel_env(
            aut_name="gadael",
            feature_flags=feature_flags,
            rule_min=30,
            planning_min=0,
            deep_min=0,
            max_steps=100,
            slow_mo=0,
        )
        self.assertEqual(env["ENABLE_AUTH_BOOTSTRAP"], "1")
        self.assertEqual(env["ENABLE_SELF_BOOTSTRAP"], "0")
        self.assertNotIn("SELF_BOOTSTRAP_URLS", env)
        self.assertEqual(env["ENABLE_VERIFIED_PROBE_PATTERN_COOLDOWN"], "1")

        feature_flags["ENABLE_VERIFIED_PROBE_PATTERN_COOLDOWN"] = False
        disabled_env = parallel_launcher._build_gui_parallel_env(
            aut_name="gadael",
            feature_flags=feature_flags,
            rule_min=30,
            planning_min=0,
            deep_min=0,
            max_steps=100,
            slow_mo=0,
        )
        self.assertEqual(disabled_env["ENABLE_VERIFIED_PROBE_PATTERN_COOLDOWN"], "0")

    def test_gadael_minimal_login_account_bootstrap_defaults_on_but_is_ablatable(self):
        feature_flags = {
            env_var: default for env_var, _label, default in parallel_launcher.GUI_FEATURES
        }
        enabled_env = parallel_launcher._build_gui_parallel_env(
            aut_name="gadael",
            feature_flags=feature_flags,
            rule_min=30,
            planning_min=0,
            deep_min=0,
            max_steps=100,
            slow_mo=0,
        )
        enabled_spec = parallel_launcher._build_run_spec_for_aut(
            aut_name="gadael",
            env=enabled_env,
            profile="custom",
        )
        self.assertEqual(enabled_env["ENABLE_AUTH_BOOTSTRAP"], "1")
        self.assertEqual(enabled_env["ENABLE_GADAEL_DOMAIN_BOOTSTRAP"], "1")
        self.assertEqual(enabled_env["AUTH_BOOTSTRAP_USERNAME"], "vector@selab.com")
        self.assertIn("gadael_auth_bootstrap.sh", enabled_spec["cmd"][2])
        self.assertIn("gadael_domain_bootstrap.py", enabled_spec["cmd"][2])

        feature_flags["ENABLE_AUTH_BOOTSTRAP"] = False
        disabled_env = parallel_launcher._build_gui_parallel_env(
            aut_name="gadael",
            feature_flags=feature_flags,
            rule_min=30,
            planning_min=0,
            deep_min=0,
            max_steps=100,
            slow_mo=0,
        )
        disabled_spec = parallel_launcher._build_run_spec_for_aut(
            aut_name="gadael",
            env=disabled_env,
            profile="custom",
        )
        self.assertEqual(disabled_env["ENABLE_AUTH_BOOTSTRAP"], "0")
        self.assertNotIn("gadael_auth_bootstrap.sh", disabled_spec["cmd"][2])
        self.assertNotIn("gadael_domain_bootstrap.py", disabled_spec["cmd"][2])

    def test_gadael_run_spec_rebuilds_local_source_instrumented_image(self):
        env = parallel_launcher._make_common_env(
            rule_min=1,
            planning_min=1,
            deep_min=1,
            max_steps=20,
            headed=False,
            enable_seed_urls=False,
            enable_similarity_route_throttling=True,
            enable_preseed=False,
            slow_mo=0,
        )

        spec = parallel_launcher._build_run_spec_for_aut(
            aut_name="gadael",
            env=env,
            profile="custom",
        )

        self.assertIn("docker compose -p", spec["cmd"][2])
        self.assertIn("docker compose -p agentoccam_parallel_gadael -f", spec["cmd"][2])
        self.assertIn("up -d --build", spec["cmd"][2])

    @mock.patch("aiguide_standalone.parallel_launcher.subprocess.check_output")
    def test_find_existing_aut_containers_filters_selected_auts(self, mock_check_output):
        mock_check_output.return_value = (
            "docker-nodebb_with_coverage_4567-1\tUp 2 minutes\n"
            "docker-timeoff_management_with_coverage_3001-1\tExited (0) 1 minute ago\n"
            "unrelated-container\tUp 5 minutes\n"
        )
        conflicts = parallel_launcher._find_existing_aut_containers(["nodebb", "timeoff", "mern"])
        self.assertEqual(
            conflicts,
            [
                {
                    "aut": "nodebb",
                    "container": "docker-nodebb_with_coverage_4567-1",
                    "status": "Up 2 minutes",
                },
                {
                    "aut": "timeoff",
                    "container": "docker-timeoff_management_with_coverage_3001-1",
                    "status": "Exited (0) 1 minute ago",
                },
            ],
        )

    @mock.patch("aiguide_standalone.parallel_launcher.subprocess.run")
    def test_stop_aut_containers_uses_compose_down_and_force_remove(self, mock_run):
        parallel_launcher._stop_aut_containers(["nodebb"])
        calls = mock_run.call_args_list
        self.assertEqual(len(calls), 2)
        self.assertEqual(
            calls[0].args[0],
            [
                "docker",
                "compose",
                "-p",
                "agentoccam_parallel_nodebb",
                "-f",
                str(parallel_launcher.SCRIPT_DIR / parallel_launcher.AUTS["nodebb"]["compose"]),
                "down",
                "-v",
            ],
        )
        self.assertEqual(
            calls[1].args[0],
            ["docker", "rm", "-f", parallel_launcher.AUTS["nodebb"]["container"]],
        )

    def test_build_run_plan_expands_aut_profile_repeat_matrix(self):
        plan = parallel_launcher._build_run_plan(
            ["parabank", "agilefant", "gadael"],
            ["dom-baseline", "role-value", "online-attention"],
            1,
        )

        self.assertEqual(len(plan), 9)
        self.assertEqual(plan[0]["display_name"], "parabank | dom-baseline | r1")
        self.assertEqual(plan[3]["display_name"], "parabank | role-value | r1")
        self.assertEqual(plan[-1]["display_name"], "gadael | online-attention | r1")
        self.assertEqual(len({item["run_key"] for item in plan}), 9)

    def test_format_coverage_display_prefers_counts_and_percentage(self):
        self.assertEqual(
            parallel_launcher._format_coverage_display(1409, 4071, 34.61, "Line"),
            "Line: 1409/4071 (34.61%)",
        )
        self.assertEqual(
            parallel_launcher._format_coverage_display(None, None, 67.5, "Branch"),
            "Branch: 67.50%",
        )
        self.assertEqual(
            parallel_launcher._format_coverage_display(None, None, None, "Line"),
            "Line: -",
        )

    def test_monitor_collect_snapshot_includes_coverage_counts(self):
        with TemporaryDirectory() as tmpdir:
            run_dir = Path(tmpdir) / "20260705" / "parabank" / "demo_run"
            logs_dir = run_dir / "logs"
            logs_dir.mkdir(parents=True)
            (logs_dir / "agent_status.json").write_text(
                json.dumps(
                    {
                        "coverage": {
                            "line_pct": 34.61,
                            "branch_pct": 67.5,
                        }
                    }
                ),
                encoding="utf-8",
            )
            (logs_dir / "coverage_history.json").write_text("[]", encoding="utf-8")
            (logs_dir / "coverage.json").write_text(
                json.dumps(
                    {
                        "summary": {
                            "coverage_trust": {
                                "tier": "comparable",
                                "covered_lines": 1409,
                                "total_lines": 4071,
                                "covered_branches": 679,
                                "total_branches": 1006,
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            proc = mock.Mock()
            proc.pid = 4321
            proc.poll.return_value = None

            snap = parallel_launcher._monitor_collect_snapshot(
                "parabank",
                proc,
                previous_cov={},
                results_root=Path(tmpdir),
                refresh_aliases=lambda _path: None,
            )

        self.assertEqual(snap["covered_lines"], 1409)
        self.assertEqual(snap["total_lines"], 4071)
        self.assertEqual(snap["covered_branches"], 679)
        self.assertEqual(snap["total_branches"], 1006)
        self.assertEqual(snap["trust_tier"], "comparable")

    @mock.patch("aiguide_standalone.parallel_launcher._launch_run_spec")
    def test_launch_parallel_group_allows_sequential_repeats_without_ablation(self, mock_launch_run_spec):
        proc = mock.Mock()
        proc.poll.return_value = None
        log_handle = mock.Mock()
        mock_launch_run_spec.return_value = ("run001_parabank_role-value_r1", proc, log_handle, 123.0)

        with TemporaryDirectory() as tmpdir, mock.patch.object(parallel_launcher, "PARALLEL_RUNS_ROOT", Path(tmpdir)):
            run_state = parallel_launcher._launch_parallel_group(
                ["parabank"],
                launch_mode="sequential",
                profile="role-value",
                rule_min=5,
                planning_min=5,
                deep_min=0,
                max_steps=100,
                refresh_sec=5,
                slow_mo=0,
                group_id="seq_repeat_demo",
                headed=False,
                enable_seed_urls=False,
                ablation_repeats=3,
                stop_existing=False,
            )

        self.assertEqual(run_state["ablation_profiles"], ["role-value"])
        self.assertEqual(run_state["ablation_repeats"], 3)
        self.assertEqual(len(run_state["run_order"]), 3)
        self.assertEqual(len(run_state["pending_specs"]), 2)
        self.assertEqual(
            [run_state["run_infos"][run_key]["repeat_index"] for run_key in run_state["run_order"]],
            [1, 2, 3],
        )
        self.assertEqual(
            [run_state["run_infos"][run_key]["profile"] for run_key in run_state["run_order"]],
            ["role-value", "role-value", "role-value"],
        )

    def test_write_ablation_report_generates_markdown_tables(self):
        run_state = {
            "group_id": "ablation_seq_demo",
            "launch_mode": "ablation-sequential",
            "ablation_profiles": ["dom-baseline", "role-value"],
            "ablation_repeats": 2,
        }
        snapshots = [
            {
                "run_key": "run001",
                "aut": "parabank",
                "label": "parabank | dom-baseline | r1",
                "display_name": "parabank | dom-baseline | r1",
                "profile": "dom-baseline",
                "repeat_index": 1,
                "repeat_total": 2,
                "pid": 1,
                "exit_code": 0,
                "results_dir": "/tmp/run001",
                "status": {"step": 101, "pages": 18},
                "history_points": 10,
                "line_pct": 12.5,
                "branch_pct": 20.0,
                "line_delta": 0.0,
                "branch_delta": 0.0,
                "trust_tier": "comparable",
            },
            {
                "run_key": "run002",
                "aut": "parabank",
                "label": "parabank | dom-baseline | r2",
                "display_name": "parabank | dom-baseline | r2",
                "profile": "dom-baseline",
                "repeat_index": 2,
                "repeat_total": 2,
                "pid": 2,
                "exit_code": 0,
                "results_dir": "/tmp/run002",
                "status": {"step": 99, "pages": 17},
                "history_points": 10,
                "line_pct": 13.5,
                "branch_pct": 21.0,
                "line_delta": 0.0,
                "branch_delta": 0.0,
                "trust_tier": "comparable",
            },
            {
                "run_key": "run003",
                "aut": "parabank",
                "label": "parabank | role-value | r1",
                "display_name": "parabank | role-value | r1",
                "profile": "role-value",
                "repeat_index": 1,
                "repeat_total": 2,
                "pid": 3,
                "exit_code": 0,
                "results_dir": "/tmp/run003",
                "status": {"step": 120, "pages": 25},
                "history_points": 12,
                "line_pct": 18.0,
                "branch_pct": 30.0,
                "line_delta": 0.0,
                "branch_delta": 0.0,
                "trust_tier": "comparable",
            },
            {
                "run_key": "run004",
                "aut": "parabank",
                "label": "parabank | role-value | r2",
                "display_name": "parabank | role-value | r2",
                "profile": "role-value",
                "repeat_index": 2,
                "repeat_total": 2,
                "pid": 4,
                "exit_code": 0,
                "results_dir": "/tmp/run004",
                "status": {"step": 118, "pages": 24},
                "history_points": 12,
                "line_pct": 19.0,
                "branch_pct": 31.0,
                "line_delta": 0.0,
                "branch_delta": 0.0,
                "trust_tier": "comparable",
            },
        ]

        with TemporaryDirectory() as tmpdir:
            report_path = parallel_launcher._write_ablation_report(Path(tmpdir), run_state, snapshots)
            self.assertIsNotNone(report_path)
            report_text = Path(report_path).read_text(encoding="utf-8")

        self.assertIn("# Sequential Comparison Report", report_text)
        self.assertIn("| Run | AUT | Profile | Repeat | Exit | Line % | Branch % | Steps | Pages | Result |", report_text)
        self.assertIn("Baseline profile: `dom-baseline`", report_text)
        self.assertIn("| role-value | 2 | 18.50 | +5.50 | 30.50 | +10.00 | 119.0 | 24.5 | 0,0 |", report_text)


if __name__ == "__main__":
    unittest.main()
