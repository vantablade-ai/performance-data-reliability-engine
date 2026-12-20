# Portfolio positioning

## GitHub repository description

Revision-aware athlete data ingestion, reconciliation and traceable performance analytics across synthetic strength, endurance and wearable providers.

## GitHub profile / engineering portfolio description

Built an offline performance data reliability engine that handles multi-provider normalization, tenant-scoped athlete identity, idempotent deliveries, historical corrections and tombstones. Computes reproducible, measured-only athlete metrics with explicit source authority and revision provenance using FastAPI and SQLite. Synthetic demonstration backed by 45 passing offline tests.

## LinkedIn technical demonstration angle

**What happens to training reports when a provider corrects yesterday's data?**

Show three provider inputs and the athlete's initial 2,400 kg-rep training volume. Resend the same delivery and show that the total stays 2,400. Correct a set from eight repetitions to six and show the live total of 2,200. Deliver an older revision and show that the correction stands. Delete the corrected set and show 1,600, then reopen the database and reproduce the same result. Finish by showing the immutable revision history and excluded estimated/overlapping measurements in the API.

Industry context: consistent reporting starts with reliable evidence. Provider deliveries, corrections, identity and measurement authority all affect the credibility of downstream analysis. This is a local engineering demonstration using synthetic data using realistic fixtures and deterministic calculations. Claims should remain within the verified behavior of the implementation.
