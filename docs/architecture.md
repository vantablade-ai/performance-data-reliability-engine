# Architecture and data contracts

## Boundaries

| Component | Responsibility |
|---|---|
| `engine/adapters` | Strict Pydantic wire schemas, unit conversions and canonical record construction |
| `engine/models.py` | Typed identities, measurements, revisions, outcomes, audit and summary contracts, metric validation |
| `engine/services/ingestion.py` | Delivery and source fingerprinting, identity resolution, revision ordering, atomic decisions |
| `engine/repository.py` and `engine/schema.sql` | Connection lifecycle, durable keys and history, current state, deterministic reconstruction |
| `engine/services/analytics.py` | One read snapshot, source authority, quality selection and deterministic calculation |
| `engine/api.py` | HTTP transport, bounded body, endpoint responses, status and error contracts |
| `engine/bootstrap.py`, `fixtures/`, `engine/demo.py` | Explicit synthetic registry, offline provider samples and executable demonstration |

## Provider contracts

Each ingest envelope has a `delivery` identifier and a `payload` object. Each record is a complete logical snapshot. Revision numbers are strict integers from 1 to 2,147,483,647 scoped to the source record. Identifiers are case-sensitive opaque ASCII strings of 1–100 characters (`A-Z`, `a-z`, digits, `_`, `-`, `.`, `:`), so provider IDs are preserved without case folding or fuzzy equivalence. Timestamp fields require ISO date/time, seconds and explicit timezone offset or `Z`, normalized to UTC with at most microsecond precision. Unknown fields are rejected.

| Provider | Source identity / revision | Athlete / session | Device / protocol | Measurement shape | Deletion |
|---|---|---|---|---|---|
| Forge | `set_id`, `version` | `lifter`, `workout` | `device`, `protocol` | `load`, `reps`, `velocity` objects | `removed: true` |
| Stride | `activity.id`, `activity.revision` | `activity.participant`, `activity.session` | fields inside `activity` | `statistics.watts`, `.elapsed`, `.pulse` | `activity.deleted: true` |
| Pulse | `sample_key`, `sequence` | `user`, `window` | `sensor`, `method` | `signals` array keyed by `kind` | `tombstone: true` |

A reading includes `value`, `unit`, and `quality` (`measured`, `estimated`, `missing`). Missing readings are emitted as a canonical null with missing quality for each known provider slot. An explicit missing reading requires null. A numeric value with missing quality, a null with measured/estimated quality, duplicate signal types, invalid revision, unsupported units or out-of-range value reject the entire provider record. Tombstones retain metadata and require no supplied readings (empty `statistics` or `signals` for the corresponding provider). Examples are in `fixtures/`.

| Metric | Accepted units | Canonical unit | Contract bounds | Meaning |
|---|---|---|---|---|
| External load | `kg`, `lb` (×0.45359237) | kg | 0–2,000 | Total external load used for a set |
| Repetitions | `count` | count | integer 0–10,000 | Completed repetitions per set |
| Bar velocity | `m/s`, `cm/s` (×0.01) | m/s | 0–20 | Nonnegative observed mean concentric set velocity in the configured protocol |
| Power | `W`, `kW` (×1,000) | W | 0–10,000 | Reported observed cycle power per source record in the configured protocol |
| Heart rate | `bpm` | bpm | 20–250 | Reported heart-rate observation in the configured protocol |
| Duration | `s`, `min` (×60), `ms` (×0.001) | s | 0–86,400 | Reported elapsed window duration |

These are synthetic contract sanity bounds, with no assertion of clinical or scientific validation. Unit conversions use decimal factors then store finite floating point numbers. Protocol and device labels are part of the record and authority match, so equal units alone cannot imply compatibility. Source identity assumes a provider issues one stable ID per logical set or observation. The implementation cannot detect the same physical set assigned two different IDs within the same authoritative provider.

## Identities and source authority

The local configuration in `fixtures/config.json` registers tenant `demo`, athlete `athlete-01`, session `session-01` and explicit mappings for the three provider athlete/session IDs. `identities` permits multiple candidate athlete mappings so the engine can detect an ambiguous mapping rather than silently choosing. A session must belong to the resolved athlete. A source that previously belonged to one canonical session or athlete cannot move to another through ingestion. Unknown mappings, ambiguous mappings or source reassignment create review outcomes. Review is a durable intake disposition. A human resolves the offline registry and submits a new delivery ID when correction is appropriate. No automatic identity merger or approval workflow exists.

The authority registry allows exactly one tuple `(provider, device, protocol)` per `(tenant, session, metric)`. A record can be valid current evidence yet excluded from an aggregate. For the demo, Forge/rack-1/squat-mean-concentric supplies load, repetitions and velocity; Stride/erg-1/cycle-summary supplies power; Pulse/strap-1/chest-summary supplies heart rate and overall window duration. Stride's duration describes the cycle segment, so it is excluded from the combined session duration. Pulse's power is also excluded. There is no fallback to another provider when an authoritative reading is missing. This avoids silently treating overlap as independent activity.

## Revision and transaction model

The key for a delivery is `(tenant, provider, delivery)`. Its fingerprint is SHA-256 of compact UTF-8 JSON with sorted object keys, preserving array order and parsed numeric representations. Whitespace and key ordering do not affect it. The normalized source revision has a separate fingerprint over the canonical record (UTC timestamp, converted values, quality, identity, device, protocol, deletion and revision). This distinguishes a new delivery of semantically equivalent data from a conflict. It is an application-defined canonicalization, rather than a claim of general JSON canonicalization interoperability.

The repository opens a new SQLite connection per operation, enables foreign keys, sets a busy timeout and explicitly closes the connection. Initialization enables WAL and applies the schema in a transaction. Ingestion starts `BEGIN IMMEDIATE` before examining delivery identities and holds the writer lock through all inserts and the current-pointer update. Readers use a single read transaction for current record and authority queries. SQLite uniqueness keys and foreign keys enforce references. Immutable delivery/revision/audit tables have update/delete rejection triggers. The audit is append-only under this schema, without cryptographic tamper-evidence against a privileged database owner.

| Condition | Outcome / reason | Canonical state |
|---|---|---|
| Same delivery key, matching hash | `duplicate / delivery_replay` | No change. Response links original disposition. |
| Same delivery key, different hash | `conflict / delivery_content_conflict` | No change; conflicting content in audit |
| Invalid record | `rejected / invalid_provider_record` | No change |
| Unresolved identity | `review / unknown_identity`, `ambiguous_identity`, `session_identity_unresolved` or `source_identity_change` | No change |
| Same source and revision, matching normalized hash | `duplicate / same_source_revision` | No change |
| Same source and revision, different normalized hash | `conflict / revision_content_conflict` | Preserve first valid content; conflicting delivery audited |
| Previously unseen lower valid revision | `stale / older_source_revision` | Store history; current unchanged |
| Higher valid live revision or first live record | `accepted / revision_applied` | Current pointer advances |
| Higher valid tombstone or first tombstone | `deleted / tombstone_applied` | Current pointer advances; no live contribution |

Valid stale records are retained, but rejected or review-required payloads only enter delivery and audit stores. Equal-revision conflicts are explicitly surfaced and require a higher valid provider revision or manual upstream resolution. If a provider supplies contradictory content for the same version, arrival order decides which valid snapshot is retained. This case has no order-independent resolution without additional authority. Identical valid revision sets without such conflicts converge on the same current state regardless of arrival ordering. A newer valid live revision may intentionally restore a tombstoned record. Older revisions never do.

The transaction includes the raw delivery, valid revision, current pointer and audit result. An unexpected database failure rolls back all writes for that attempt. The caller can retry the original delivery ID. The offline `Repository.reconcile(tenant)` rebuilds pointers atomically from `MAX(revision)` grouped by tenant/provider/source key, including tombstones, without replaying raw payloads or changing immutable history. It is invoked and checked in the demo. To reconcile an existing local database manually:

```sh
.venv/bin/python -c 'from engine.repository import Repository; Repository("performance.db").reconcile("demo")'
```

Providers without stable revisions need explicit upstream ordering tokens, authoritative periodic snapshots, deletion manifests, watermarking, comparison rules and/or review of conflicting versions. Receipt time alone cannot establish the correct historical state.

## Analytics methodology

Current live snapshots are sorted by provider and source ID. The analytics layer filters every metric by the authority tuple and uses measured values only for numeric performance outputs. It never joins load and repetitions from different records. Every summary includes relevant provider, record, revision, device and protocol references, with the tenant and session at the summary level.

| Output | Method |
|---|---|
| Volume load (kg-reps) | Sum of `external_load_kg × repetitions` for complete authorized measured sets. Incomplete/estimated pairs excluded and counted. An actual measured zero can yield zero. |
| Mean bar velocity (m/s) | Arithmetic mean of observed set-level mean velocities, equal weight per record, neither rep-weighted nor time-weighted. |
| Maximum observed set-mean concentric velocity (m/s; API field `peak_bar_velocity_m_s`) | Maximum of the measured set-level mean concentric velocities, not instantaneous intra-repetition peak. |
| Average power (W) | Arithmetic mean of authorized observed power records, equal record weight, not time-weighted. In demo one record reports the cycling segment summary. |
| Duration (s) | Maximum authorized observed whole-session elapsed duration, not sum of potentially overlapping windows. Includes only measured values. |
| Quality/completeness | Counts of measured, estimated and missing authorized reading slots. Completeness = (measured + estimated)/all authorized slots; measured fraction = measured/all authorized slots. Authority-excluded slots are separately counted. |

Numeric calculations return null if no eligible measurements exist. Sum and means use `math.fsum` and round to nine decimal places for display. Quality fractions are null with no authorized slots. Completeness covers known slots in live records only. It cannot establish whether a provider failed to deliver an entire record or activity. Volume load is a simple operational measure and does not represent mechanical work or physiological training load.

## Limitations and extension

The implementation has a single SQLite database and synthetic configuration. Mapping and authority changes are operator-managed and the configuration registry itself has no version history. Review outcomes are durable but no workflow transitions or resolution endpoint are provided. Large read results (apart from the paginated audit) are unpaginated and the engine recomputes summaries rather than caching them. Production work includes governed identity mapping, authentication and authorization, provider signatures/credentials, encryption and privacy controls, migration strategy, retention, monitoring, load/concurrency benchmarks and scientifically validated protocol definitions. No production load or external integrations were tested.

A future evidence-grounded interpretation service can consume `Summary`, `MeasurementView` and revision references as typed inputs, capture an immutable configuration and data snapshot, and link interpretations to the source revisions. It can use the Controlled AI implementation's evidence/policy separation after these additional governance and validation needs are addressed. No inference or AI decision-making is implemented here.
