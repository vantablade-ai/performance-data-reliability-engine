import hashlib
import json
from datetime import datetime, timezone

from pydantic import ValidationError

from engine.adapters import PROVIDERS, normalize
from engine.models import DeliveryEvent, Outcome
from engine.repository import Repository


def canonical(value):
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )


def fingerprint(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


class Ingestion:
    def __init__(self, repository: Repository):
        self.repository = repository

    def ingest(self, tenant: str, provider: str, event: DeliveryEvent) -> Outcome:
        if provider not in PROVIDERS:
            raise ValueError("unsupported_provider")
        raw = canonical(event.payload)
        if len(raw.encode()) > 32768:
            raise ValueError("payload_too_large")
        digest = fingerprint(event.payload)
        with self.repository.connection(write=True) as db:
            if not db.execute("SELECT 1 FROM tenants WHERE tenant=?", (tenant,)).fetchone():
                raise LookupError("unknown_tenant")
            prior = db.execute(
                "SELECT fingerprint FROM deliveries WHERE tenant=? AND provider=? AND delivery=?",
                (tenant, provider, event.delivery),
            ).fetchone()
            if prior:
                status, reason = (
                    ("duplicate", "delivery_replay")
                    if prior[0] == digest
                    else ("conflict", "delivery_content_conflict")
                )
                result = self._audit(db, tenant, provider, event, raw, digest, status, reason)
                original = db.execute(
                    "SELECT id,status,reason,record,revision FROM audit WHERE tenant=? AND provider=? "
                    "AND delivery=? ORDER BY id LIMIT 1",
                    (tenant, provider, event.delivery),
                ).fetchone()
                return result.model_copy(
                    update={
                        "original_audit_id": original["id"],
                        "original_status": original["status"],
                        "original_reason": original["reason"],
                        "record": original["record"],
                        "revision": original["revision"],
                    }
                )
            db.execute(
                "INSERT INTO deliveries VALUES(?,?,?,?,?)",
                (tenant, provider, event.delivery, raw, digest),
            )
            try:
                source = normalize(provider, event.payload)
            except (ValidationError, ValueError, TypeError, OverflowError):
                return self._audit(
                    db, tenant, provider, event, raw, digest, "rejected", "invalid_provider_record"
                )
            identity = db.execute(
                "SELECT athlete FROM identities WHERE tenant=? AND provider=? "
                "AND external_athlete=?",
                (tenant, provider, source.external_athlete),
            ).fetchall()
            if len(identity) != 1:
                reason = "unknown_identity" if not identity else "ambiguous_identity"
                return self._audit(
                    db, tenant, provider, event, raw, digest, "review", reason, source
                )
            athlete = identity[0][0]
            session = db.execute(
                """SELECT s.* FROM session_bindings b JOIN sessions s
                USING(tenant,session) WHERE b.tenant=? AND b.provider=? AND b.external_session=?""",
                (tenant, provider, source.external_session),
            ).fetchone()
            if not session or session["athlete"] != athlete:
                return self._audit(
                    db,
                    tenant,
                    provider,
                    event,
                    raw,
                    digest,
                    "review",
                    "session_identity_unresolved",
                    source,
                )
            key = (tenant, provider, source.record)
            current = db.execute(
                """SELECT r.* FROM current_records c JOIN revisions r
                USING(tenant,provider,record,revision)
                WHERE c.tenant=? AND c.provider=? AND c.record=?""",
                key,
            ).fetchone()
            if current and (
                current["athlete"] != athlete or current["session"] != session["session"]
            ):
                return self._audit(
                    db,
                    tenant,
                    provider,
                    event,
                    raw,
                    digest,
                    "review",
                    "source_identity_change",
                    source,
                )
            normalized = source.model_dump(mode="json")
            source_hash = fingerprint(normalized)
            same = db.execute(
                "SELECT fingerprint FROM revisions WHERE tenant=? AND provider=? "
                "AND record=? AND revision=?",
                (*key, source.revision),
            ).fetchone()
            if same:
                status, reason = (
                    ("duplicate", "same_source_revision")
                    if same[0] == source_hash
                    else ("conflict", "revision_content_conflict")
                )
            else:
                db.execute(
                    "INSERT INTO revisions VALUES(?,?,?,?,?,?,?,?,?)",
                    (
                        *key,
                        source.revision,
                        source_hash,
                        canonical(normalized),
                        athlete,
                        session["session"],
                        event.delivery,
                    ),
                )
                if current and source.revision < current["revision"]:
                    status, reason = "stale", "older_source_revision"
                else:
                    db.execute(
                        """INSERT INTO current_records VALUES(?,?,?,?)
                        ON CONFLICT(tenant,provider,record) DO UPDATE SET revision=excluded.revision""",
                        (*key, source.revision),
                    )
                    status, reason = (
                        ("deleted", "tombstone_applied")
                        if source.deleted
                        else ("accepted", "revision_applied")
                    )
            return self._audit(db, tenant, provider, event, raw, digest, status, reason, source)

    @staticmethod
    def _audit(db, tenant, provider, event, raw, digest, status, reason, source=None):
        cursor = db.execute(
            "INSERT INTO audit(tenant,provider,delivery,payload,fingerprint,status,"
            "reason,created_at,record,revision) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                tenant,
                provider,
                event.delivery,
                raw,
                digest,
                status,
                reason,
                datetime.now(timezone.utc).isoformat(),
                source.record if source else None,
                source.revision if source else None,
            ),
        )
        return Outcome(
            status=status,
            reason=reason,
            audit_id=cursor.lastrowid,
            record=source.record if source else None,
            revision=source.revision if source else None,
        )
