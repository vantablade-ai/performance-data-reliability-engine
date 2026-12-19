"""Three synthetic wire contracts. No commercial provider integration."""

from decimal import Decimal
from typing import Annotated, Literal

from pydantic import Field, StrictFloat, StrictInt

from engine.models import UNITS, Identifier, Measurement, Model, Quality, Revision, SourceRevision

Timestamp = Annotated[
    str,
    Field(
        max_length=40,
        pattern=r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?(Z|[+-]\d{2}:\d{2})$",
    ),
]


class Reading(Model):
    value: StrictFloat | StrictInt | None
    unit: str = Field(max_length=20)
    quality: Quality


# Conversion factors are exact contract constants; no equivalence of devices is inferred.
CONVERSIONS = {
    "external_load": {"kg": 1, "lb": 0.45359237},
    "repetitions": {"count": 1},
    "bar_velocity": {"m/s": 1, "cm/s": 0.01},
    "power": {"W": 1, "kW": 1000},
    "heart_rate": {"bpm": 1},
    "duration": {"s": 1, "min": 60, "ms": 0.001},
}


def measurement(metric: str, reading: Reading | None) -> Measurement:
    if reading is None:
        return Measurement(metric=metric, value=None, unit=UNITS[metric], quality=Quality.MISSING)
    if reading.unit not in CONVERSIONS[metric]:
        raise ValueError("unsupported_unit")
    if reading.value is not None and reading.value < 0:
        raise ValueError("negative_measurement")
    value = (
        None
        if reading.value is None
        else float(Decimal(str(reading.value)) * Decimal(str(CONVERSIONS[metric][reading.unit])))
    )
    return Measurement(
        metric=metric,
        value=0.0 if value == 0 else value,
        unit=UNITS[metric],
        quality=reading.quality,
    )


class Strength(Model):
    set_id: Identifier
    version: Revision
    lifter: Identifier
    workout: Identifier
    recorded_at: Timestamp
    device: Identifier
    protocol: Identifier
    removed: bool = Field(False, strict=True)
    load: Reading | None = None
    reps: Reading | None = None
    velocity: Reading | None = None


class EnduranceMeta(Model):
    id: Identifier
    revision: Revision
    participant: Identifier
    session: Identifier
    at: Timestamp
    device: Identifier
    protocol: Identifier
    deleted: bool = Field(False, strict=True)


class Endurance(Model):
    activity: EnduranceMeta
    statistics: dict[Literal["watts", "elapsed", "pulse"], Reading] = Field(max_length=3)


class Wearable(Model):
    user: Identifier
    window: Identifier
    sample_key: Identifier
    sequence: Revision
    captured: Timestamp
    sensor: Identifier
    method: Identifier
    tombstone: bool = Field(False, strict=True)
    signals: list["Signal"] = Field(max_length=3)


class Signal(Reading):
    kind: Literal["power", "duration", "heart_rate"]


PROVIDERS = {"forge", "stride", "pulse"}


def normalize(provider: str, payload: dict) -> SourceRevision:
    if provider == "forge":
        p = Strength.model_validate(payload)
        readings = [
            ("external_load", p.load),
            ("repetitions", p.reps),
            ("bar_velocity", p.velocity),
        ]
        args = dict(
            record=p.set_id,
            revision=p.version,
            external_athlete=p.lifter,
            external_session=p.workout,
            timestamp=p.recorded_at,
            deleted=p.removed,
            device=p.device,
            protocol=p.protocol,
        )
    elif provider == "stride":
        p = Endurance.model_validate(payload)
        a = p.activity
        readings = [
            (metric, p.statistics.get(key))
            for key, metric in [
                ("watts", "power"),
                ("elapsed", "duration"),
                ("pulse", "heart_rate"),
            ]
        ]
        args = dict(
            record=a.id,
            revision=a.revision,
            external_athlete=a.participant,
            external_session=a.session,
            timestamp=a.at,
            deleted=a.deleted,
            device=a.device,
            protocol=a.protocol,
        )
    elif provider == "pulse":
        p = Wearable.model_validate(payload)
        signals = {s.kind: s for s in p.signals}
        if len(signals) != len(p.signals):
            raise ValueError("duplicate_metric")
        readings = [(metric, signals.get(metric)) for metric in ["power", "duration", "heart_rate"]]
        args = dict(
            record=p.sample_key,
            revision=p.sequence,
            external_athlete=p.user,
            external_session=p.window,
            timestamp=p.captured,
            deleted=p.tombstone,
            device=p.sensor,
            protocol=p.method,
        )
    else:
        raise ValueError("unsupported_provider")
    # Tombstones carry identity and revision only; supplied values are rejected.
    if args["deleted"] and any(r is not None for _, r in readings):
        raise ValueError("tombstone_has_measurements")
    return SourceRevision(
        provider=provider,
        **args,
        measurements=[] if args["deleted"] else [measurement(metric, r) for metric, r in readings],
    )
