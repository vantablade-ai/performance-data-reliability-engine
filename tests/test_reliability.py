import sqlite3
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path

import pytest

from engine.bootstrap import load, seed
from engine.demo import demonstrate
from engine.repository import Repository
from engine.services.analytics import Analytics


def tombstone(payload, version):
    return {k: v for k, v in payload.items() if k not in {"load", "reps", "velocity"}} | {
        "version": version,
        "removed": True,
    }


def test_delivery_and_revision_idempotency(send, repo, summary):
    payload = load("forge")[0]
    assert send(payload).status == "accepted"
    assert send(dict(reversed(list(payload.items())))).reason == "delivery_replay"
    equivalent = deepcopy(payload)
    equivalent["recorded_at"] = "2026-12-01T14:00:00Z"
    equivalent["velocity"] = {"value": 0.6, "unit": "m/s", "quality": "measured"}
    assert send(equivalent, "d2").reason == "same_source_revision"
    assert summary().volume_load_kg_reps == 800
    assert len(repo.history("demo", "forge", "set-1")) == 1
    assert len(repo.audit("demo")) == 3


def test_delivery_conflict_preserved(send, repo, summary):
    payload = load("forge")[0]
    send(payload)
    payload["reps"]["value"] = 1
    result = send(payload)
    assert result.status == "conflict"
    assert result.reason == "delivery_content_conflict"
    assert repo.audit("demo", reviews=True)[0]["payload"] == payload
    with repo.connection() as db:
        assert db.execute("SELECT COUNT(*) FROM deliveries").fetchone()[0] == 1
    assert summary().volume_load_kg_reps == 800


def test_equal_revision_conflict_and_valid_retry(send, repo, summary):
    payload = load("forge")[0]
    send(payload)
    payload["reps"]["value"] = 5
    assert send(payload, "d2").reason == "revision_content_conflict"
    assert summary().volume_load_kg_reps == 800
    payload["version"] = 2
    assert send(payload, "d3").status == "accepted"
    assert summary().volume_load_kg_reps == 500
    assert [r["source"]["revision"] for r in repo.history("demo", "forge", "set-1")] == [1, 2]


def test_corrections_stale_tombstones_and_reconciliation(send, repo, summary):
    payload = load("forge")[0]
    send(payload | {"version": 3})
    assert send(payload, "d2").status == "stale"
    assert summary().volume_load_kg_reps == 800
    deletion = tombstone(payload, 4)
    assert send(deletion, "d3").status == "deleted"
    assert send(payload | {"version": 2}, "d4").status == "stale"
    assert send(payload, "d5").status == "duplicate"
    assert summary().volume_load_kg_reps is None
    with repo.connection(write=True) as db:
        db.execute("DELETE FROM current_records")
    repo.reconcile("demo")
    assert summary().volume_load_kg_reps is None
    with repo.connection() as db:
        assert db.execute("SELECT revision FROM current_records").fetchone()[0] == 4
    assert [x["source"]["revision"] for x in repo.history("demo", "forge", "set-1")] == [1, 2, 3, 4]


def test_tombstone_first_and_newer_restore(send, summary):
    payload = load("forge")[0]
    assert send(tombstone(payload, 2)).status == "deleted"
    assert send(payload, "d2").status == "stale"
    assert summary().volume_load_kg_reps is None
    assert send(payload | {"version": 3}, "d3").status == "accepted"
    assert summary().volume_load_kg_reps == 800


def test_invalid_revision_does_not_advance_watermark(send, repo, summary):
    payload = load("forge")[0]
    send(payload)
    invalid = deepcopy(payload)
    invalid["version"] = 99
    invalid["reps"]["value"] = -2
    assert send(invalid, "d2").status == "rejected"
    assert send(payload | {"version": 2}, "d3").status == "accepted"
    assert summary().volume_load_kg_reps == 800
    assert len(repo.history("demo", "forge", "set-1")) == 2


def test_unknown_ambiguous_and_session_mismatch(send, repo, summary):
    payload = load("forge")[0]
    assert send(payload | {"lifter": "unknown"}).reason == "unknown_identity"
    assert send(payload | {"workout": "unknown"}, "d2").reason == "session_identity_unresolved"
    with repo.connection(write=True) as db:
        db.execute("INSERT INTO athletes VALUES('demo','athlete-02','Alex Synthetic')")
        db.execute("INSERT INTO identities VALUES('demo','forge','lifter-7','athlete-02')")
    assert send(payload, "d3").reason == "ambiguous_identity"
    assert summary().volume_load_kg_reps is None
    assert len(repo.audit("demo", reviews=True)) == 3


def test_no_source_reassignment(send, repo, summary):
    payload = load("forge")[0]
    send(payload)
    with repo.connection(write=True) as db:
        db.execute("INSERT INTO athletes VALUES('demo','other','Other')")
        db.execute("INSERT INTO sessions VALUES('demo','other-session','other','Other')")
        db.execute("INSERT INTO identities VALUES('demo','forge','other-id','other')")
        db.execute(
            "INSERT INTO session_bindings VALUES('demo','forge','other-workout','other-session')"
        )
    result = send(payload | {"version": 2, "lifter": "other-id", "workout": "other-workout"}, "d2")
    assert result.reason == "source_identity_change"
    assert summary().volume_load_kg_reps == 800


def test_tenant_isolation(send, repo, summary):
    seed(repo, "other")
    payload = load("forge")[0]
    assert send(payload).status == "accepted"
    payload["reps"]["value"] = 2
    assert send(payload, tenant="other").status == "accepted"
    assert summary().volume_load_kg_reps == 800
    assert Analytics(repo).summary("other", "session-01").volume_load_kg_reps == 200
    assert len(repo.audit("other")) == 1
    with pytest.raises(LookupError):
        send(payload, tenant="unknown")


def test_atomic_rollback_after_current_update(send, repo, summary):
    # Fail at the final durable audit write, after the revision and pointer are written.
    with repo.connection(write=True) as db:
        db.execute(
            "CREATE TRIGGER fail_audit BEFORE INSERT ON audit BEGIN SELECT RAISE(ABORT,'fault'); END"
        )
    with pytest.raises(sqlite3.IntegrityError):
        send(load("forge")[0])
    with repo.connection(write=True) as db:
        for table in ["deliveries", "revisions", "current_records", "audit"]:
            assert db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0
        db.execute("DROP TRIGGER fail_audit")
    assert summary().volume_load_kg_reps is None
    assert send(load("forge")[0]).status == "accepted"


def test_concurrent_replay_and_revisions(send, repo, summary):
    payload = load("forge")[0]
    with ThreadPoolExecutor(max_workers=8) as pool:
        outcomes = list(pool.map(lambda _: send(payload), range(12)))
    assert sum(outcome.status == "accepted" for outcome in outcomes) == 1
    assert summary().volume_load_kg_reps == 800
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda n: send(payload | {"version": n}, f"d{n}"), [8, 4, 6, 2, 7, 3, 5]))
    with repo.connection() as db:
        assert db.execute("SELECT revision FROM current_records").fetchone()[0] == 8
    assert len(repo.history("demo", "forge", "set-1")) == 8


@pytest.mark.parametrize("table", ["deliveries", "revisions", "audit"])
def test_immutable_history(send, repo, table):
    send(load("forge")[0])
    with pytest.raises(sqlite3.IntegrityError), repo.connection(write=True) as db:
        db.execute(f"DELETE FROM {table}")
    with pytest.raises(sqlite3.IntegrityError), repo.connection(write=True) as db:
        db.execute(f"UPDATE {table} SET tenant='demo'")


def test_persistence_across_reopen(send, repo, summary):
    send(load("forge")[0])
    reopened = Repository(Path(repo.path))
    assert Analytics(reopened).summary("demo", "session-01") == summary()
    assert len(reopened.history("demo", "forge", "set-1")) == 1


def test_demo_actual_results(tmp_path):
    report = demonstrate(tmp_path / "demo.db")
    assert [s["volume_load_kg_reps"] for s in report["stages"]] == [
        2400,
        2400,
        2200,
        2200,
        1600,
        1600,
    ]
    assert report["reopened_results_identical"]


def test_replay_of_review_identifies_original_disposition(send):
    payload = load("forge")[0] | {"lifter": "unmapped"}
    first = send(payload)
    replay = send(payload)
    assert replay.status == "duplicate"
    assert replay.original_status == "review"
    assert replay.original_reason == "unknown_identity"
    assert replay.original_audit_id == first.audit_id


def test_reconciliation_order_independent(tmp_path):
    from engine.models import DeliveryEvent
    from engine.services.ingestion import Ingestion

    payload = load("forge")[0]
    corrected = deepcopy(payload)
    corrected["version"] = 2
    corrected["reps"]["value"] = 6
    events = [payload, corrected, tombstone(payload, 3)]
    results = []
    for index, order in enumerate([[0, 1, 2], [2, 0, 1], [1, 2, 0]]):
        repo = Repository(tmp_path / f"order{index}.db")
        seed(repo)
        for i in order:
            Ingestion(repo).ingest(
                "demo", "forge", DeliveryEvent(delivery=f"d{i}", payload=events[i])
            )
        repo.reconcile("demo")
        results.append(Analytics(repo).summary("demo", "session-01"))
    assert results[0] == results[1] == results[2]
