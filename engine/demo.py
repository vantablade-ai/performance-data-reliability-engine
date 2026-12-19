"""Offline executable evidence; all displayed metrics come from current-state queries."""

import json
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from engine.bootstrap import load, seed
from engine.models import DeliveryEvent
from engine.repository import Repository
from engine.services.analytics import Analytics
from engine.services.ingestion import Ingestion


def demonstrate(path):
    repository = Repository(path)
    seed(repository)
    service = Ingestion(repository)
    stages = []

    def send(provider, delivery, payload):
        return service.ingest("demo", provider, DeliveryEvent(delivery=delivery, payload=payload))

    def report(label, outcome=None):
        summary = Analytics(repository).summary("demo", "session-01")
        row = {
            "stage": label,
            "outcome": outcome.status if outcome else "accepted",
            "reason": outcome.reason if outcome else "initial_revisions_applied",
            "volume_load_kg_reps": summary.volume_load_kg_reps,
            "mean_bar_velocity_m_s": summary.mean_bar_velocity_m_s,
            "peak_bar_velocity_m_s": summary.peak_bar_velocity_m_s,
            "average_power_w": summary.average_power_w,
            "duration_s": summary.duration_s,
            "quality_counts": summary.quality_counts,
            "completeness": summary.completeness,
            "volume_provenance": [
                ref.model_dump(mode="json") for ref in summary.provenance.get("volume_load", [])
            ],
        }
        stages.append(row)

    sets = load("forge")
    for i, payload in enumerate(sets):
        assert send("forge", f"forge-{i}", payload).status == "accepted"
    for provider in ["stride", "pulse"]:
        assert send(provider, f"{provider}-1", load(provider)).status == "accepted"
    report("initial")
    report("duplicate", send("forge", "forge-0", sets[0]))
    correction = deepcopy(sets[2])
    correction["version"] = 3
    correction["reps"]["value"] = 6
    report("correction", send("forge", "correction-3", correction))
    stale = deepcopy(sets[2])
    stale["version"] = 2
    report("out_of_order", send("forge", "late-2", stale))
    tombstone = {k: v for k, v in correction.items() if k not in {"load", "reps", "velocity"}}
    tombstone.update(version=4, removed=True)
    report("deletion", send("forge", "delete-4", tombstone))
    report("stale_replay", send("forge", "old-after-delete", correction))
    before_reconcile = Analytics(repository).summary("demo", "session-01")
    repository.reconcile("demo")
    reconciled = Analytics(repository).summary("demo", "session-01")
    assert reconciled == before_reconcile
    final = reconciled.model_dump(mode="json")
    reopened = Analytics(Repository(path)).summary("demo", "session-01").model_dump(mode="json")
    assert final == reopened
    return {
        "stages": stages,
        "current_summary": final,
        "current_measurements": [
            m.model_dump(mode="json")
            for m in Analytics(repository).measurements("demo", "session-01")
        ],
        "revision_history": repository.history("demo", "forge", "set-3"),
        "reconciled_results_identical": reconciled == before_reconcile,
        "reopened_results_identical": final == reopened,
    }


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        print(json.dumps(demonstrate(Path(directory) / "demo.db"), indent=2))
