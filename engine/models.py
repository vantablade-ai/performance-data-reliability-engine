from datetime import datetime, timezone
from enum import Enum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Identifier = Annotated[str, Field(min_length=1, max_length=100, pattern=r"^[A-Za-z0-9_.:-]+$")]
Revision = Annotated[int, Field(strict=True, ge=1, le=2147483647)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class Tenant(Model):
    tenant: Identifier


class Athlete(Tenant):
    athlete: Identifier
    name: str = Field(min_length=1, max_length=100)


class ProviderIdentity(Tenant):
    provider: Identifier
    external_athlete: Identifier
    athlete: Identifier


class TrainingSession(Tenant):
    session: Identifier
    athlete: Identifier
    label: str = Field(min_length=1, max_length=100)


class SourceIdentity(Model):
    provider: Identifier
    record: Identifier


class Quality(str, Enum):
    MEASURED = "measured"
    ESTIMATED = "estimated"
    MISSING = "missing"


Metric = Literal["external_load", "repetitions", "bar_velocity", "power", "heart_rate", "duration"]
UNITS = {
    "external_load": "kg",
    "repetitions": "count",
    "bar_velocity": "m/s",
    "power": "W",
    "heart_rate": "bpm",
    "duration": "s",
}
LIMITS = {
    "external_load": 2000,
    "repetitions": 10000,
    "bar_velocity": 20,
    "power": 10000,
    "heart_rate": 250,
    "duration": 86400,
}


class Measurement(Model):
    metric: Metric
    value: float | None
    unit: str
    quality: Quality

    @model_validator(mode="after")
    def semantics(self):
        if self.unit != UNITS[self.metric]:
            raise ValueError("noncanonical_unit")
        if (self.value is None) != (self.quality == Quality.MISSING):
            raise ValueError("missing_value_quality_mismatch")
        if self.value is not None:
            if not 0 <= self.value <= LIMITS[self.metric]:
                raise ValueError("metric_out_of_range")
            if self.metric == "heart_rate" and self.value < 20:
                raise ValueError("heart_rate_out_of_range")
            if self.metric == "repetitions" and not self.value.is_integer():
                raise ValueError("repetitions_must_be_integral")
        return self


class SourceRevision(SourceIdentity):
    revision: Revision
    external_athlete: Identifier
    external_session: Identifier
    timestamp: datetime
    deleted: bool = Field(False, strict=True)
    device: Identifier
    protocol: Identifier
    measurements: list[Measurement] = Field(max_length=12)

    @field_validator("timestamp")
    @classmethod
    def aware(cls, value):
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("timezone_required")
        return value.astimezone(timezone.utc)

    @model_validator(mode="after")
    def unique_metrics(self):
        keys = [m.metric for m in self.measurements]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate_metric")
        if self.deleted and self.measurements:
            raise ValueError("tombstone_has_measurements")
        return self


class DeliveryEvent(Model):
    delivery: Identifier
    payload: dict


ProcessingStatus = Literal[
    "accepted", "deleted", "duplicate", "stale", "conflict", "rejected", "review"
]


class Outcome(Model):
    status: ProcessingStatus
    reason: str
    audit_id: int
    original_audit_id: int | None = None
    original_status: ProcessingStatus | None = None
    original_reason: str | None = None
    record: str | None = None
    revision: int | None = None


class Provenance(SourceIdentity):
    revision: Revision
    device: Identifier
    protocol: Identifier


class CurrentRecord(Tenant):
    athlete: Identifier
    session: Identifier
    source: SourceRevision


class AuditEntry(Tenant):
    id: int
    provider: str
    delivery: str
    payload: dict
    fingerprint: str
    status: ProcessingStatus
    reason: str
    created_at: str
    record: str | None
    revision: int | None


class RevisionEntry(Tenant):
    athlete: Identifier
    session: Identifier
    source: SourceRevision
    fingerprint: str
    delivery: str


class MeasurementView(Provenance):
    timestamp: datetime
    measurement: Measurement
    authoritative: bool
    exclusion_reason: str | None


class Summary(Tenant):
    athlete: Identifier
    session: Identifier
    volume_load_kg_reps: float | None
    mean_bar_velocity_m_s: float | None
    peak_bar_velocity_m_s: float | None
    average_power_w: float | None
    duration_s: float | None
    quality_counts: dict[str, int]
    completeness: float | None
    measured_fraction: float | None
    excluded_measurements: int
    volume_sets_included: int
    volume_sets_incomplete: int
    provenance: dict[str, list[Provenance]]
    methodology: str = (
        "authority-v1: measured only, equal sample weights, max reported session duration"
    )


class Error(Model):
    code: str
    message: str
    outcome: Outcome | None = None
