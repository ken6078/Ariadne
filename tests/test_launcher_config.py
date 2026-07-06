import unittest

from aiguide_standalone.launcher_config import (
    SUPERVISOR_AGGRESSIVE_OVERRIDES,
    SUPERVISOR_SAFE_OVERRIDES,
    apply_registry_env,
    format_config_health,
)


class TestLauncherConfigRegistry(unittest.TestCase):
    def test_supervisor_safe_defaults_are_guarded(self):
        env = {}
        apply_registry_env(env, SUPERVISOR_SAFE_OVERRIDES)

        self.assertEqual(env["ENABLE_SUPERVISOR_TOOL"], "1")
        self.assertEqual(env["SUPERVISOR_CANDIDATE_TTL_STEPS"], "8")
        self.assertEqual(env["SUPERVISOR_STRUCTURED_MAX_CANDIDATES"], "2")
        self.assertEqual(env["ENABLE_SUPERVISOR_SIBLING_CANDIDATES"], "0")
        self.assertEqual(env["ENABLE_SUPERVISOR_OUTCOME_GUARD"], "1")
        self.assertEqual(env["ENABLE_SUPERVISOR_BUDGET_GUARD"], "1")

    def test_supervisor_aggressive_reenables_sibling_and_larger_budget(self):
        env = {}
        apply_registry_env(env, SUPERVISOR_AGGRESSIVE_OVERRIDES)

        self.assertEqual(env["ENABLE_SUPERVISOR_TOOL"], "1")
        self.assertEqual(env["SUPERVISOR_CANDIDATE_TTL_STEPS"], "24")
        self.assertEqual(env["SUPERVISOR_STRUCTURED_MAX_CANDIDATES"], "4")
        self.assertEqual(env["ENABLE_SUPERVISOR_SIBLING_CANDIDATES"], "1")
        self.assertEqual(env["SUPERVISOR_MAX_ACCEPTS_PER_WINDOW"], "8")

    def test_config_health_marks_supervisor_settings_inactive_when_tool_off(self):
        env = {}
        apply_registry_env(env, {"ENABLE_SUPERVISOR_TOOL": False})

        health = "\n".join(format_config_health(env))
        self.assertIn("Inactive settings", health)
        self.assertIn("Supervisor", health)


if __name__ == "__main__":
    unittest.main()
