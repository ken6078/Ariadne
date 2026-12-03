"""Validate saved cold/warm evidence and compute measured summary (no estimates)."""

import argparse
import json
from pathlib import Path
from statistics import mean
from core.page_objects import TraceAnalyzer, validate_po
from experiments.po_reuse.evaluate import write


def analyze(root):
    runs = json.loads((root / "runs.json").read_text())
    seed = json.loads((root / "seed.json").read_text())
    audits = []
    for run in runs:
        directory = root / f"trial-{run['trial']}"
        initial = json.loads((directory / "initial-state.json").read_text())
        alpha = json.loads((directory / "Alpha-database.json").read_text())
        beta = json.loads((directory / "Beta-database.json").read_text())
        repo = json.loads((directory / "Beta-repository.json").read_text())
        traces = [
            json.loads(p.read_text()) for p in (directory / "po/traces").glob("*.json")
        ]
        dispatched = {
            a["sequence"]: a
            for a in map(
                json.loads, (directory / "po/actions.jsonl").read_text().splitlines()
            )
        }
        events = [
            json.loads(line)
            for line in (directory / "events.jsonl").read_text().splitlines()
        ]
        assert [e["entries"] for e in events if e["kind"] == "initial_repository"] == [
            0
        ]
        assert sum(e["kind"] == "initial_authenticated_context" for e in events) == 1
        dropdowns = [t for t in traces if t.get("component_type") == "dropdown"]
        assert all(
            a == dispatched[a["sequence"]] for t in dropdowns for a in t["actions"]
        )
        cold = [t for t in dropdowns if not t["replay"]]
        warm = [t for t in dropdowns if t["replay"]]
        assert len(cold) == len(warm) == len(repo) == 1
        definition = next(iter(repo.values()))["definition"]
        validate_po(definition)
        assert definition["source_trace_id"] == cold[0]["id"]
        assert all(t["accepted"] and TraceAnalyzer.qualifies(t) for t in dropdowns)
        assert (
            cold[0]["actions"][0]["component_id"]
            != warm[0]["actions"][0]["component_id"]
        )
        assert (
            cold[0]["actions"][0]["page_before"] != warm[0]["actions"][0]["page_before"]
        )
        entry = next(iter(repo.values()))
        assert (
            entry["successes"] == 1
            and entry["failures"] == 0
            and not entry["unreliable"]
        )
        assert len(entry["generation_history"]) == len(entry["reuse_history"]) == 1
        by_id = lambda state: {c["id"]: c for c in state["cards"]}
        before, after_cold, after_warm = map(by_id, (initial, alpha, beta))
        targets = [t for t in seed["tasks"] if t["family"] == "Dropdown"]
        a, b = seed["cards"]
        assert (
            a != b
            and before[a]["list_id"] != targets[0]["target_list_id"]
            and before[b]["list_id"] != targets[1]["target_list_id"]
        )
        assert (
            after_cold[a]["list_id"] == targets[0]["target_list_id"]
            and after_cold[b]["list_id"] == before[b]["list_id"]
        )
        assert (
            after_warm[a]["list_id"] == targets[0]["target_list_id"]
            and after_warm[b]["list_id"] == targets[1]["target_list_id"]
        )
        for trace in dropdowns:
            assert all(
                not e["failed"] and e["status"] < 400
                for e in trace["actions"][-1]["api_evidence"]
            )
        audits.append(
            dict(
                trial=run["trial"],
                cold_trace_id=cold[0]["id"],
                warm_trace_id=warm[0]["id"],
                definition_id=definition["id"],
                different_component_instances=True,
                alpha_done_beta_unchanged=True,
                both_done_after_warm=True,
                http_mutation_evidence_count=sum(
                    len(t["actions"][-1]["api_evidence"]) for t in dropdowns
                ),
            )
        )
    assert len({r["initial_state_sha256"] for r in runs}) == 1
    summary = dict(
        trials=len(runs),
        generation_attempts=sum(r["generation_attempts"] for r in runs),
        generated=sum(r["generated"] for r in runs),
        reuse_attempts=sum(r["reuse_attempts"] for r in runs),
        reuse_successes=sum(r["reuse_successes"] for r in runs),
        completed=sum(r["completed"] for r in runs),
        task_count=sum(r["task_count"] for r in runs),
        mean_execution_seconds=mean(r["execution_seconds"] for r in runs),
        mean_cold_task_seconds=mean(r["task_seconds"][0] for r in runs),
        mean_warm_task_seconds=mean(r["task_seconds"][1] for r in runs),
        browser_actions=sum(r["browser_action_count"] for r in runs),
        mean_browser_actions=mean(r["browser_action_count"] for r in runs),
        llm_tokens=sum(r["llm_tokens"] for r in runs),
        llm_calls=sum(r["llm_calls"] for r in runs),
        fallback_count=sum(r["fallback_count"] for r in runs),
        database_verified=all(all(r["database_verified"]) for r in runs),
    )
    summary.update(
        generation_success_rate=summary["generated"] / summary["generation_attempts"],
        reuse_success_rate=summary["reuse_successes"] / summary["reuse_attempts"],
        task_completion_rate=summary["completed"] / summary["task_count"],
    )
    write(root / "summary.json", summary)
    write(root / "evidence-audit.json", audits)
    write(root.parent / "generated-dropdown.json", definition)
    print(json.dumps(summary, indent=2))
    return summary


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("root", type=Path)
    analyze(p.parse_args().root)
