from __future__ import annotations

import os
import re
import signal
import subprocess
import time
from pathlib import Path
from typing import Any


def compose_project_name(aut_name: str) -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "_", str(aut_name).strip().lower())
    return f"agentoccam_parallel_{slug or 'aut'}"


def find_running_agents(script_dir: Path) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    try:
        out = subprocess.check_output(["ps", "-eo", "pid=,etimes=,args="], text=True, timeout=5)
    except Exception:
        return results

    current_pid = os.getpid()
    script_pat = re.compile(
        r"(^|/)(main\.py|run_aiguide_python\.sh|run_ablation\.sh|run_parallel_auts\.sh|run_parallel_headless_120_60_30\.sh|parallel_launcher\.py)(\s|$)"
    )
    for line in out.splitlines():
        parts = line.strip().split(None, 2)
        if len(parts) < 3:
            continue
        try:
            pid = int(parts[0])
            elapsed_s = int(parts[1])
        except ValueError:
            continue
        cmd = parts[2]
        if pid == current_pid:
            continue
        if str(script_dir) not in cmd and " main.py" not in cmd:
            continue
        if not script_pat.search(cmd):
            continue
        results.append({"pid": pid, "elapsed_s": elapsed_s, "cmd": cmd})
    return results


def terminate_agents(agents: list[dict[str, Any]], timeout_s: int = 15) -> dict[str, int]:
    term_count = 0
    kill_count = 0
    for agent in agents:
        try:
            os.kill(agent["pid"], signal.SIGTERM)
            term_count += 1
        except OSError:
            continue

    deadline = time.time() + timeout_s
    still_running = {agent["pid"] for agent in agents}
    while still_running and time.time() < deadline:
        finished = set()
        for pid in still_running:
            try:
                os.kill(pid, 0)
            except OSError:
                finished.add(pid)
        still_running -= finished
        if still_running:
            time.sleep(0.5)

    for pid in list(still_running):
        try:
            os.kill(pid, signal.SIGKILL)
            kill_count += 1
        except OSError:
            pass
    return {"terminated": term_count, "killed": kill_count}


def terminate_proc_group(proc: subprocess.Popen[str], sig: int) -> bool:
    if proc.poll() is not None:
        return False
    try:
        os.killpg(proc.pid, sig)
        return True
    except Exception:
        try:
            if sig == signal.SIGTERM:
                proc.terminate()
            else:
                proc.kill()
            return True
        except Exception:
            return False


def terminate_run_processes(procs: dict[str, subprocess.Popen[str]], timeout_s: int = 20) -> dict[str, int]:
    terminated = 0
    killed = 0
    for proc in procs.values():
        if terminate_proc_group(proc, signal.SIGTERM):
            terminated += 1

    deadline = time.time() + max(1, timeout_s)
    while time.time() < deadline:
        if all(proc.poll() is not None for proc in procs.values()):
            break
        time.sleep(0.5)

    for proc in procs.values():
        if proc.poll() is None and terminate_proc_group(proc, signal.SIGKILL):
            killed += 1

    return {"terminated": terminated, "killed": killed}


def stop_all_aut_containers(auts_meta: dict[str, dict[str, Any]], script_dir: Path) -> None:
    for aut_name, aut_meta in auts_meta.items():
        compose = script_dir / aut_meta["compose"]
        subprocess.run(
            [
                "docker",
                "compose",
                "-p",
                compose_project_name(aut_name),
                "-f",
                str(compose),
                "down",
                "-v",
            ],
            cwd=script_dir,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )


def find_existing_aut_containers(auts: list[str], auts_meta: dict[str, dict[str, Any]]) -> list[dict[str, str]]:
    if not auts:
        return []
    try:
        out = subprocess.check_output(
            ["docker", "ps", "-a", "--format", "{{.Names}}\t{{.Status}}"],
            text=True,
            timeout=5,
        )
    except Exception:
        return []

    wanted = {auts_meta[aut]["container"]: aut for aut in auts if aut in auts_meta}
    conflicts: list[dict[str, str]] = []
    for line in out.splitlines():
        if not line.strip():
            continue
        name, _, status = line.partition("\t")
        aut_name = wanted.get(name)
        if aut_name:
            conflicts.append({"aut": aut_name, "container": name, "status": status or "unknown"})
    return conflicts


def stop_aut_containers(auts: list[str], auts_meta: dict[str, dict[str, Any]], script_dir: Path) -> None:
    for aut in auts:
        aut_meta = auts_meta.get(aut)
        if not aut_meta:
            continue
        compose = script_dir / aut_meta["compose"]
        subprocess.run(
            [
                "docker",
                "compose",
                "-p",
                compose_project_name(aut),
                "-f",
                str(compose),
                "down",
                "-v",
            ],
            cwd=script_dir,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        subprocess.run(
            ["docker", "rm", "-f", aut_meta["container"]],
            cwd=script_dir,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
