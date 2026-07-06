from __future__ import annotations

from dataclasses import dataclass
import os

from agent_framework import (
    BlackBoxCoverageTracker,
    CoverageTracker,
    CausalReviser,
    DirectedGraph,
    InMemoryEventPublisher,
    PlaywrightAuditor,
    PlanningNode,
    ResourcePool,
    TaskGraph,
    TaskOrchestrator,
)
from agent_framework.line_branch_coverage import IstanbulImplementation
from .browser_drivers import MockDriver, PlaywrightDriver


@dataclass
class AppRuntime:
    browser: object
    orchestrator: TaskOrchestrator
    reviser: CausalReviser
    planning_tree: TaskGraph
    resource_pool: ResourcePool
    event_publisher: InMemoryEventPublisher
    coverage_tracker: CoverageTracker
    blackbox_coverage_tracker: BlackBoxCoverageTracker
    auditor: PlaywrightAuditor
    site_map: DirectedGraph


class DependencyInjector:
    def __init__(self, env: dict[str, str] | None = None) -> None:
        self.env = env or dict(os.environ)

    def build_runtime(self) -> AppRuntime:
        planning_tree = self._build_default_planning_tree()
        resource_pool = ResourcePool()
        browser = self._build_browser_driver()
        orchestrator = TaskOrchestrator(planning_tree=planning_tree, resource_pool=resource_pool)
        coverage_tracker = CoverageTracker()
        orchestrator.register_observer(coverage_tracker)

        telemetry_collector = None
        coverage_url = self.env.get("ISTANBUL_COVERAGE_URL", "").strip()
        if coverage_url:
            telemetry_collector = IstanbulImplementation(base_url=coverage_url)
            # P35: Do NOT reset Istanbul at startup — let it accumulate naturally.

        blackbox_coverage_tracker = BlackBoxCoverageTracker(
            output_path=self.env.get("BLACKBOX_COVERAGE_OUTPUT", "/app/output/coverage.json"),
            telemetry_collector=telemetry_collector,
        )
        orchestrator.register_observer(blackbox_coverage_tracker)

        auditor_timeout_ms = int(self.env.get("PLAYWRIGHT_TIMEOUT_MS", "8000"))
        auditor = PlaywrightAuditor(timeout_ms=auditor_timeout_ms)
        auditor.register_observer(coverage_tracker)
        auditor.register_observer(blackbox_coverage_tracker)

        event_publisher = InMemoryEventPublisher()
        reviser = CausalReviser(
            planning_tree=planning_tree,
            event_publisher=event_publisher,
            task_orchestrator=orchestrator,
        )

        site_map = DirectedGraph()

        return AppRuntime(
            browser=browser,
            orchestrator=orchestrator,
            reviser=reviser,
            planning_tree=planning_tree,
            resource_pool=resource_pool,
            event_publisher=event_publisher,
            coverage_tracker=coverage_tracker,
            blackbox_coverage_tracker=blackbox_coverage_tracker,
            auditor=auditor,
            site_map=site_map,
        )

    def _build_browser_driver(self):
        explicit_driver = self.env.get("BROWSER_DRIVER", "").strip().lower()
        enable_playwright = self.env.get("ENABLE_PLAYWRIGHT", "1").lower() in {"1", "true", "yes"}

        if explicit_driver:
            driver_type = explicit_driver
        else:
            driver_type = "playwright" if enable_playwright else "mock"

        headless = self.env.get("PLAYWRIGHT_HEADLESS", "1").lower() in {"1", "true", "yes"}
        # rlenvforapp 相容: PY_AGENT_HEADLESS=0 → headed mode
        py_headless = self.env.get("PY_AGENT_HEADLESS", "").strip().lower()
        if py_headless and py_headless not in ("1", "true", "yes", "on"):
            headless = False
        if self.env.get("SHOW_BROWSER", "0").lower() in {"1", "true", "yes"}:
            headless = False
        # HEADED_MODE=1 → headless=False (explicit GUI toggle)
        if self.env.get("HEADED_MODE", "0").lower() in {"1", "true", "yes"}:
            headless = False
        timeout_ms = int(self.env.get("PLAYWRIGHT_TIMEOUT_MS", "8000"))
        slow_mo = int(self.env.get("PLAYWRIGHT_SLOW_MO", "0"))
        base_url = self.env.get("AUT_ROOT_URL", self.env.get("BASE_URL", ""))

        if driver_type == "mock":
            return MockDriver(seed_url=base_url or "https://mock.local")

        if driver_type == "playwright":
            return PlaywrightDriver(headless=headless, timeout_ms=timeout_ms, base_url=base_url, slow_mo=slow_mo)

        raise ValueError(f"Unsupported BROWSER_DRIVER: {driver_type}")

    def _build_default_planning_tree(self) -> TaskGraph:
        tree = TaskGraph()

        open_page = PlanningNode(
            goal="open_page",
            post_conditions=["PAGE_READY"],
        )
        fill_form = PlanningNode(
            goal="fill_form",
            pre_conditions=["PAGE_READY"],
            post_conditions=["FORM_FILLED"],
        )
        submit_form = PlanningNode(
            goal="submit_form",
            pre_conditions=["FORM_FILLED"],
            post_conditions=["FORM_SUBMITTED"],
        )

        tree.add_node(open_page)
        tree.add_node(fill_form)
        tree.add_node(submit_form)

        return tree
