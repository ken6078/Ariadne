"""Paired controlled failure-injection evaluation using frozen production paths."""

import argparse
import gzip
import hashlib
import json
import os
import random
from datetime import datetime, timezone
from pathlib import Path
import subprocess
import sys
import time
from experiments.po_reuse.evaluate import Environment, request, write


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--trials", type=int, default=10)
    p.add_argument("--port", type=int, default=3360)
    p.add_argument("--docker", default="docker")
    p.add_argument("--prefix", default="covweb-dropdown-failures")
    p.add_argument("--seed", type=int, default=20261203)
    p.add_argument("--scenarios", nargs="+", default=["control", "dom_structure", "selector_change", "missing_option", "action_failure", "postcondition_failure", "partial_execution"])
    args = p.parse_args()
    if args.trials < 1:
        p.error("positive trials required")
    out = args.output.resolve()
    if out.exists() and any(out.iterdir()):
        p.error("Use an empty output directory")
    out.mkdir(parents=True, exist_ok=True)
    e = Environment(args.docker, args.port, args.prefix)
    runs = []
    manifest = dict(
        trials=args.trials,
        scenarios=args.scenarios,
        instrumentation="Evaluation-only injection and passive PostgreSQL replay-boundary snapshots",
        started_utc=datetime.now(timezone.utc).isoformat(),
        randomization_seed=args.seed,
        execution_order=[],
        python=sys.version,
        groups={g: json.loads((Path("experiments/dropdown_comparison") / (g+".json")).read_text()) for g in "BC"},
        mode="task-conditioned main.run; rules-only",
        budgets=dict(max_agent_steps=20, timeout_minutes=5, worker_timeout_seconds=180),
        implementation_sha256={
            str(path): hashlib.sha256(path.read_bytes()).hexdigest()
            for path in map(
                Path,
                [
                    "main.py",
                    "core/page_objects.py",
                    "core/dropdown_objects.py",
                    "strategies/dropdown_tasks.py",
                    "strategies/form_ops.py",
                    "core/component_memory.py",
                    "core/structured_observer.py",
                    "infrastructure/browser_drivers.py",
                    "resources/page_objects/po.schema.json",
                    "experiments/dropdown_failures/evaluate.py",
                    "experiments/dropdown_failures/worker.py",
                    "experiments/dropdown_po/worker.py",
                    "experiments/po_reuse/worker.py",
                ],
            )
        },
        status="running",
        port=args.port,
        image=e.cmd(
            "image",
            "inspect",
            "agentoccam/4gaboards:3.1.9-coverage",
            "--format",
            "{{.Id}}",
        )
        .decode()
        .strip(),
    )
    try:
        e.setup()
        spec = e.seed()
        write(out / "seed.json", spec)
        dump = e.cmd(
            "exec",
            "-e",
            "PGPASSWORD=notpassword",
            e.db,
            "pg_dump",
            "-U",
            "postgres",
            "-d",
            "4gaBoards",
            "--clean",
            "--if-exists",
            "--no-owner",
            "--no-privileges",
        )
        manifest["snapshot_sha256"] = hashlib.sha256(dump).hexdigest()
        with gzip.open(out / "initial-database.sql.gz", "wb") as f:
            f.write(dump)
        tasks = [
            dict(
                goal="Move " + label + " seed card to Done",
                start_url=e.base + "/cards/" + card,
                component_label="Move Card To List",
                option="Done",
            )
            for label, card in zip(("Alpha", "Beta"), spec["cards"])
        ]
        write(out / "goals.json", tasks)
        rng = random.Random(args.seed)
        for index in range(args.trials * len(args.scenarios)):
            trial = index % args.trials
            scenario = args.scenarios[index // args.trials]
            order = list("BC")
            rng.shuffle(order)
            manifest["execution_order"].append(dict(scenario=scenario, trial=trial, order=order))
            write(out / "manifest.json", manifest)
            for group in order:
                directory = out / scenario / f"trial-{trial}" / group
                directory.mkdir(parents=True)
                e.reset(dump)
                initial = e.state()
                write(directory / "initial-state.json", initial)
                token = request(
                    e.base + "/api/access-tokens",
                    {
                        "emailOrUsername": "po-evaluation@selab.test",
                        "password": "Evaluation!234",
                    },
                )["item"]
                env = dict(os.environ)
                # Equal rules-only budget and deterministic per-pair PRNG seed.
                env["PYTHONHASHSEED"] = str(args.seed + trial)
                env.update(
                    AUT_NAME="4gaboards",
                    AUT_ROOT_URL=e.base,
                    MAX_AGENT_STEPS="20",
                    TIMEOUT_MIN="5",
                    ENABLE_PLAYWRIGHT="1",
                    PLAYWRIGHT_HEADLESS="1",
                    SHOW_BROWSER="0",
                    HEADED_MODE="0",
                    PY_AGENT_HEADLESS="1",
                    PLAYWRIGHT_TIMEOUT_MS="3000",
                    PLAYWRIGHT_SLOW_MO="0",
                    ENABLE_KNOWLEDGE_PERSISTENCE="0",
                    ENABLE_SEED_URLS="0",
                    ENABLE_AUTH_BOOTSTRAP="0",
                    LLM_CLASSIFY="0",
                    LLM_FILL="0",
                    ENABLE_LLM_DIAGNOSTIC="0",
                    ENABLE_LLM_ISP="0",
                    LLM_PROVIDER="openai",
                    OPENAI_API_KEY="",
                    GEMINI_API_KEY="",
                    PO_EVAL_AUTH_TOKEN=token,
                    EXPERIMENT_GROUP=group,
                    **manifest["groups"][group]["environment"],
                    PO_DIRECTORY=str(directory / "po"),
                    RESULTS_ROOT_DIR=str(directory / "agent"),
                    RESULTS_RUN_BASENAME="evaluation",
                    RESULTS_DAY="trial",
                    RESULTS_ALIAS_SCOPE="none",
                    BLACKBOX_COVERAGE_OUTPUT=str(directory / "coverage.json"),
                    ISTANBUL_COVERAGE_URL=e.coverage.removesuffix("/coverage"),
                    DROPDOWN_TASK_FILE=str(out / "goals.json"),
                    DROPDOWN_EVAL_OUTPUT=str(directory),
                    DROPDOWN_EVAL_DOCKER=args.docker,
                    DROPDOWN_EVAL_PREFIX=args.prefix,
                    TRIAL=str(trial),
                    FAULT_SCENARIO=scenario,
                    CAPTURE_STEP_SCREENSHOTS="0",
                )
                write(directory / "configuration.json", {
                    k:v for k,v in env.items() if k in {
                        "AUT_NAME", "AUT_ROOT_URL", "MAX_AGENT_STEPS", "TIMEOUT_MIN",
                        "ENABLE_PLAYWRIGHT", "PLAYWRIGHT_HEADLESS", "PLAYWRIGHT_TIMEOUT_MS",
                        "PLAYWRIGHT_SLOW_MO", "ENABLE_KNOWLEDGE_PERSISTENCE", "ENABLE_SEED_URLS",
                        "ENABLE_AUTH_BOOTSTRAP", "LLM_CLASSIFY", "LLM_FILL", "ENABLE_LLM_DIAGNOSTIC",
                        "ENABLE_LLM_ISP", "LLM_PROVIDER", "EXPERIMENT_GROUP", "PYTHONHASHSEED",
                        "COMPONENT_MEMORY_ENABLED", "PO_TRACE_ENABLED", "PO_GENERATION_ENABLED",
                        "PO_REUSE_ENABLED"}})
                tick = time.perf_counter()
                with (directory / "agent.log").open("w") as log:
                    process = subprocess.run(
                        [sys.executable, "-m", "experiments.dropdown_failures.worker"],
                        env=env,
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        timeout=180,
                    )
                elapsed = time.perf_counter() - tick
                write(directory / "final-state.json", e.state())
                events = [
                    json.loads(line)
                    for line in (directory / "events.jsonl").read_text().splitlines()
                ]
                gen = [x for x in events if x["kind"] == "dropdown_generation"]
                reuse = [x for x in events if x["kind"] == "po_replay"]
                worker = json.loads((directory / "worker.json").read_text())
                db_checks = []
                for label, card, target in [
                    (label, card, task["target_list_id"])
                    for label, card, task in zip(
                        ("Alpha", "Beta"),
                        spec["cards"],
                        [t for t in spec["tasks"] if t["family"] == "Dropdown"],
                    )
                ]:
                    path = directory / (label + "-database.json")
                    state = json.loads(path.read_text()) if path.exists() else {"cards": []}
                    db_checks.append(
                        any(
                            c["id"] == card and c["list_id"] == target
                            for c in state["cards"]
                        )
                    )
                task_events = [x for x in events if x["kind"] == "dropdown_task"]
                run = dict(
                    trial=trial,
                    scenario=scenario,
                    group=group,
                    generation_attempts=len(gen),
                    generated=sum(x["generated"] for x in gen),
                    reuse_attempts=len(reuse),
                    reuse_successes=sum(x["success"] for x in reuse),
                    database_verified=db_checks,
                    completed=sum(db_checks),
                    task_count=2,
                    execution_seconds=elapsed,
                    task_seconds=[x["duration"] for x in task_events],
                    browser_action_count=worker["browser_actions"],
                    executor_commands=worker["executor_commands"],
                    llm_calls=worker["llm_calls"],
                    llm_tokens=worker["llm_tokens"],
                    fallback_count=sum(
                        bool((x.get("po_outcome") or {}).get("fallback")) or x["provenance"]["memory_fallback"] for x in task_events
                    ),
                    initial_state_sha256=hashlib.sha256(
                        json.dumps(initial, sort_keys=True).encode()
                    ).hexdigest(),
                    exit_code=process.returncode,
                )
                run["phases"] = task_events
                run["memory_attempts"] = sum(x["provenance"]["memory_attempted"] for x in task_events)
                run["memory_successes"] = sum(x["provenance"]["memory_success"] for x in task_events)
                run["javascript_evaluations"] = worker["javascript_evaluations"]
                run["successful"] = bool(all(db_checks) and process.returncode == 0 and
                    len(task_events) == 2 and all(x["completed"] for x in task_events))
                run["mechanism_valid"] = bool(len(task_events) == 2 and
                    task_events[0]["provenance"]["mechanism"] == "exploration" and
                    task_events[1]["provenance"]["mechanism"] ==
                    {"A": "exploration", "B": "component_memory", "C": "generated_po"}[group])
                run["expected_task_outcome"] = bool(all(db_checks[:1]) and db_checks[1] == (scenario != "missing_option"))
                runs.append(run)
                write(out / "runs.json", runs)
                print(json.dumps({k:run[k] for k in ("scenario", "trial", "group", "successful", "mechanism_valid", "execution_seconds", "memory_successes", "reuse_successes")}), flush=True)
        manifest["status"] = (
            "completed" if all(r["exit_code"] == 0 for r in runs) else "worker-failed"
        )
    finally:
        manifest["implementation_unchanged"] = all(
            hashlib.sha256(Path(path).read_bytes()).hexdigest() == digest
            for path, digest in manifest["implementation_sha256"].items()
        )
        manifest["finished_utc"] = datetime.now(timezone.utc).isoformat()
        e.close()
        write(out / "manifest.json", manifest)
    if manifest["status"] != "completed":
        raise SystemExit("Non-successful experiment; inspect raw evidence")


if __name__ == "__main__":
    main()
