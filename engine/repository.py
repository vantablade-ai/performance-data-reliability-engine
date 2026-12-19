"""Short-lived connections; serialized writers; consistent read snapshots."""

import json
import sqlite3
from contextlib import contextmanager
from importlib.resources import files
from pathlib import Path

from engine.models import CurrentRecord, SourceRevision


class Repository:
    def __init__(self, path: str | Path):
        self.path = str(path)
        if self.path == ":memory:":
            raise ValueError("use a file database: connections are operation-scoped")
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.executescript(files("engine").joinpath("schema.sql").read_text())
        finally:
            db.close()

    @contextmanager
    def connection(self, write=False):
        db = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("PRAGMA foreign_keys=ON")
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        except BaseException:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def current(db, tenant, session):
        rows = db.execute(
            """SELECT r.* FROM current_records c JOIN revisions r
            USING(tenant,provider,record,revision) WHERE r.tenant=? AND r.session=?
            ORDER BY r.provider,r.record""",
            (tenant, session),
        )
        return [
            CurrentRecord(
                tenant=tenant,
                athlete=r["athlete"],
                session=r["session"],
                source=SourceRevision.model_validate_json(r["source"]),
            )
            for r in rows
        ]

    def reconcile(self, tenant):
        """Rebuild current pointers from the highest valid persisted revisions, including tombstones."""
        with self.connection(write=True) as db:
            db.execute("DELETE FROM current_records WHERE tenant=?", (tenant,))
            db.execute(
                """INSERT INTO current_records
                SELECT tenant,provider,record,MAX(revision) FROM revisions WHERE tenant=?
                GROUP BY tenant,provider,record""",
                (tenant,),
            )

    def history(self, tenant, provider, record):
        with self.connection() as db:
            rows = db.execute(
                """SELECT * FROM revisions WHERE tenant=? AND provider=? AND record=?
                ORDER BY revision""",
                (tenant, provider, record),
            )
            return [
                dict(
                    source=json.loads(r["source"]),
                    fingerprint=r["fingerprint"],
                    delivery=r["delivery"],
                    tenant=r["tenant"],
                    athlete=r["athlete"],
                    session=r["session"],
                )
                for r in rows
            ]

    def audit(self, tenant, limit=100, after=0, reviews=False):
        with self.connection() as db:
            rows = db.execute(
                """SELECT * FROM audit WHERE tenant=? AND id>?
                AND (?=0 OR status IN ('review','conflict','rejected')) ORDER BY id LIMIT ?""",
                (tenant, after, reviews, limit),
            )
            return [dict(r) | {"payload": json.loads(r["payload"])} for r in rows]

    def athletes(self, tenant):
        with self.connection() as db:
            return [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM athletes WHERE tenant=? ORDER BY athlete", (tenant,)
                )
            ]

    def sessions(self, tenant, athlete):
        with self.connection() as db:
            return [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM sessions WHERE tenant=? AND athlete=? ORDER BY session",
                    (tenant, athlete),
                )
            ]
