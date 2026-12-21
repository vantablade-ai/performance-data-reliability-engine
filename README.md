# Performance Data Reliability System

[![CI](https://github.com/vantablade-ai/performance-data-reliability-engine/actions/workflows/ci.yml/badge.svg)](https://github.com/vantablade-ai/performance-data-reliability-engine/actions/workflows/ci.yml)

An engineering implementation for reliable athlete measurement pipelines, developed by VantaBlade. Python · FastAPI · Pydantic · SQLite · pytest · Ruff.


## From reliable measurements to AI-assisted decisions

The [Performance Decision Intelligence System](https://github.com/vantablade-ai/performance-decision-intelligence-engine) builds on the measurement contracts and revision history implemented here. It consumes reproducible exports, computes strength-training observations and supplies validated evidence to a bounded AI reasoning provider.

A historical correction can change a session's calculated volume from 2,400 to 2,200 kg-reps. The downstream system demonstrates why that correction matters: a previously approved training adjustment becomes stale and execution is blocked until the current evidence is reassessed.

The projects are independently runnable. The integration uses versioned exports, not live synchronization; the AI-assisted workflow uses synthetic training data, a default mock provider and an optional OpenAI adapter that has not been evaluated live.

## The challenge

Performance technology companies ingest heterogeneous measurements from training hardware, endurance systems and wearables. Providers resend deliveries, correct historical records and sometimes delete data. If the reporting layer treats every delivery as new activity or trusts arrival order, the same athlete can receive inconsistent training totals and misleading downstream analysis.

This implementation normalizes three synthetic provider contracts, resolves athlete and session identities explicitly, preserves immutable delivery and revision history, selects the highest valid source revision and computes traceable performance summaries from current records. A correction or tombstone changes the next query immediately.

## Try it offline

Requires Python 3.11+ and make. Installation requires access to Python packages once. After dependencies are present, the demo and tests use synthetic fixtures and local SQLite only.

```sh
make install
make demo
make test
make check
make run
```

`make demo` builds a fresh temporary database each time and prints calculated JSON. `make run` seeds a local synthetic tenant named `demo` in `performance.db` and starts FastAPI on `127.0.0.1:8000`. Set `DATABASE_PATH` to use a different file. Interactive API documentation is at `http://127.0.0.1:8000/docs`.

## Architecture

```mermaid
flowchart LR
  F[Forge strength] --> A[Provider adapters]
  S[Stride endurance] --> A
  P[Pulse wearable] --> A
  A --> V[Typed validation and normalization]
  V --> I[Identity and session mapping]
  I --> R[Revision reconciliation]
  R -->|one SQLite transaction| D[(Deliveries and audit)]
  R -->|valid unique revisions| H[(Immutable revisions)]
  H --> C[(Current revision pointers)]
  C --> W[Metric authority and quality rules]
  W --> M[Deterministic summaries]
  D --> Q[Review and history API]
  H --> Q
  M --> E[Summary and measurement API]
```

The three simulated providers use a flat strength set, a nested endurance activity and a wearable array of signals. The adapters support explicit units, timezone-aware timestamps and measured, estimated or missing values. Provider names and all data are synthetic. See [architecture and data contracts](docs/architecture.md).

## Reliability invariants

- Delivery identity is `(tenant, provider, delivery)`. Repeated identical content is idempotent. Different content under the same identity yields a conflict and an audit entry.
- Logical source identity is `(tenant, provider, record)`. Valid revisions retain complete snapshots and SHA-256 fingerprints, even when they arrive late.
- The highest valid revision is authoritative. An equal revision with different normalized content yields an explicit conflict. Invalid or unresolved records cannot advance the current pointer.
- Tombstones remain current until a strictly newer valid revision arrives. Older revisions cannot resurrect a deleted record.
- Athlete and session mappings are explicit and tenant scoped. Unknown, ambiguous or reassigned identities require review.
- Current state and audit commit together in a serialized SQLite transaction. Reconciliation rebuilds pointers from the highest valid persisted revisions, including deletions.
- Metric authority is selected per session, metric, provider, device and protocol. Overlapping sources remain inspectable while only authorized measurements enter calculations.
- Measured-only calculations preserve source revision references. Missing and estimated values remain distinguishable. Missing values are never zero-filled.

## Demonstration results

A synthetic athlete completes three squat sets and a cycle segment during a 45-minute training window. Forge reports the sets, Stride reports cycle power and elapsed time, and Pulse reports the training window duration and heart rate. The overlapping wearable power and cycle duration are excluded by authority rules.

| Stage | Processing outcome | Volume load (kg-reps) |
|---|---|---:|
| Initial multi-provider ingestion | accepted | 2,400 |
| Repeat same delivery | duplicate | 2,400 |
| Correct third set from eight to six reps (revision 3) | accepted | 2,200 |
| Late revision 2 | stale | 2,200 |
| Delete third set (revision 4) | deleted | 1,600 |
| Replay revision 3 after deletion | duplicate | 1,600 |

Final computed summary: mean of measured set-mean concentric velocities **0.55 m/s**, maximum observed set-mean concentric velocity **0.60 m/s** (not instantaneous intra-repetition peak velocity), average observed cycle power **240 W**, session duration **2,700 s (45 min)**. The initial authoritative readings comprise 11 measured and one estimated observation. The final summary has nine measured observations and three excluded measurements. A missing heart-rate reading from Stride remains visible as `null` in the measurement view. The estimated third-set velocity never contributes to measured-only metrics. Reconciliation and database reopening reproduce the final summary exactly.

[Actual machine-generated demonstration JSON](docs/demo-output.json) contains the current measurement views, quality counts, provenance and full correction/deletion history.

## API usage

Seed and start with `make run`. Send a fixture with an immutable delivery ID inside a JSON envelope. From the repository root:

```sh
.venv/bin/python -c 'import json; p=json.load(open("fixtures/forge.json"))[0]; print(json.dumps({"delivery":"strength-1","payload":p}))' \
  | curl -sS -X POST http://127.0.0.1:8000/tenants/demo/ingest/forge \
      -H 'Content-Type: application/json' --data-binary @-

curl -sS http://127.0.0.1:8000/tenants/demo/sessions/session-01/summary
curl -sS http://127.0.0.1:8000/tenants/demo/records/forge/set-1/revisions
```

All routes below except health use the prefix `/tenants/{tenant}`.

| Method and path | Purpose |
|---|---|
| `POST /ingest/{provider}` | Ingest one delivery for `forge`, `stride` or `pulse` |
| `GET /athletes` | List configured athletes |
| `GET /athletes/{athlete}` | Retrieve an athlete |
| `GET /athletes/{athlete}/sessions` | List configured sessions |
| `GET /sessions/{session}` | Retrieve a session |
| `GET /sessions/{session}/records` | Current source snapshots, including tombstones |
| `GET /sessions/{session}/measurements` | Current live measurements with quality, authority and provenance |
| `GET /sessions/{session}/summary` | Recomputed performance metrics and source references |
| `GET /records/{provider}/{record}/revisions` | Immutable valid revision history |
| `GET /audit?limit=100&after=0&reviews=true` | Processing outcomes, optionally review/conflict/rejection only |
| `GET /health` (unprefixed) | SQLite readiness |

Ingestion statuses are `201` applied revision/tombstone, `200` duplicate or stale, `202` review, `409` conflict, `422` rejected provider record or invalid envelope, `413` size limit, `400` unsupported provider or invalid JSON values, `404` unknown tenant and `503` database error. Every processed event returns or embeds an outcome with status, reason and audit ID. Errors use `{code, message}` plus an `outcome` for audited processing failures. Delivery replays identify the original audit ID and processing disposition. Body size is limited to 40,000 bytes and canonical provider payloads to 32,768 bytes. IDs and metric collections have bounded sizes and audit pages are capped at 500 rows.

Tenant namespacing demonstrates data isolation only. The API has no production authentication or authorization. Keep it local and use synthetic data.

## Verification

Executed locally on Python 3.14.4 with SQLite and the pinned runtime/test packages from an existing local environment.

- **45 tests passed, zero skipped.** Includes normalization, unit conversion, timezones, identity isolation, invalid/missing values, quality separation, replay and revision conflicts, correction, deletion, concurrent writes, rollback, deterministic reconciliation, restart and in-memory ASGI API contracts.
- Ruff lint and format checks passed. Python compilation passed.
- Offline demonstration completed and reproduced the current summary after reconciliation and reopen. Independent demo runs produced byte-identical JSON.
- Local Uvicorn startup and shutdown succeeded. The sandbox prevented a loopback TCP client request, while in-memory ASGI API tests passed.
- Local fresh installation was blocked by package-index connectivity, but [GitHub Actions run #1](https://github.com/vantablade-ai/performance-data-reliability-engine/actions/runs/50556400085) succeeded on Python 3.11, 3.12, 3.13 and 3.14, including fresh dependency installation, lint, formatting, compilation, tests and the offline demonstration. See [verification record](docs/verification.md) for exact commands and limitations.

## Engineering trade-offs and scope

SQLite WAL with per-operation connections and serialized writes favors an inspectable, atomic single-file implementation. Summaries are recomputed from the current revision pointers on demand. An explicit authority tuple prevents combining numerically similar measurements from different devices or methods. The synthetic source contracts require monotonic integer revisions and stable logical record IDs. Production providers without these guarantees need version-aware polling, authoritative snapshots, reconciliation of deletion markers, upstream change tokens or human review.

The implementation demonstrates synthetic engineering behavior. Scientific validity, device calibration, physiological inference, coaching decisions, production concurrency/load, provider connectivity, privacy controls, operational retention, migrations and real athlete identity governance require separate work. Completeness describes known authoritative measurement slots and cannot detect an entire missing activity. See [architecture](docs/architecture.md) for calculations and limitations.

## Related engineering work

This implementation applies the adapter and identity-review patterns of `reliable-data-intake-pipeline`, the revision and transaction patterns of `backend-reliability-case-study`, the immutable event and idempotency patterns of `reliable-webhook-workflow`, and the typed evidence and provenance concepts of `controlled-ai-decision-pipeline` to the performance domain. Domain contracts, authority rules, revision reconciliation and calculations were implemented independently. The sibling repositories were inspected read-only. See [infrastructure audit](docs/infrastructure-audit.md).
