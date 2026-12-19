from copy import deepcopy
from datetime import timezone

import pytest

from engine.adapters import normalize
from engine.bootstrap import load
from engine.models import Quality


def test_strength_normalization():
    payload = load("forge")[0]
    payload["load"] = {"value": 220, "unit": "lb", "quality": "measured"}
    record = normalize("forge", payload)
    assert record.timestamp.hour == 14
    assert record.timestamp.tzinfo == timezone.utc
    assert record.measurements[0].value == pytest.approx(99.7903214)
    assert record.measurements[1].value == 8
    assert record.measurements[2].value == 0.6


def test_endurance_normalization():
    record = normalize("stride", load("stride"))
    assert record.external_session == "ride-91"
    assert [(m.unit, m.value, m.quality) for m in record.measurements] == [
        ("W", 240, Quality.MEASURED),
        ("s", 1800, Quality.MEASURED),
        ("bpm", None, Quality.MISSING),
    ]


def test_wearable_normalization():
    record = normalize("pulse", load("pulse"))
    assert record.external_athlete == "wearer-3"
    assert [(m.metric, m.value, m.quality) for m in record.measurements] == [
        ("power", 310, Quality.ESTIMATED),
        ("duration", 2700, Quality.MEASURED),
        ("heart_rate", 142, Quality.MEASURED),
    ]


@pytest.mark.parametrize(
    "replacement",
    [
        {"value": -5, "unit": "kg", "quality": "measured"},
        {"value": 3000, "unit": "kg", "quality": "measured"},
        {"value": 100, "unit": "N", "quality": "measured"},
        {"value": None, "unit": "kg", "quality": "measured"},
        {"value": 0, "unit": "kg", "quality": "missing"},
        {"value": "100", "unit": "kg", "quality": "measured"},
        {"value": True, "unit": "kg", "quality": "measured"},
    ],
)
def test_invalid_measurements(replacement):
    payload = load("forge")[0]
    payload["load"] = replacement
    with pytest.raises(ValueError):
        normalize("forge", payload)


@pytest.mark.parametrize(
    "field,value",
    [
        ("version", True),
        ("version", 0),
        ("version", 1.5),
        ("recorded_at", "2026-12-01T08:00:00"),
        ("recorded_at", "1234567890"),
        ("lifter", " "),
        ("removed", "false"),
    ],
)
def test_invalid_identity_metadata(field, value):
    payload = load("forge")[0]
    payload[field] = value
    with pytest.raises(ValueError):
        normalize("forge", payload)


def test_missing_not_zero():
    payload = load("forge")[0]
    del payload["load"]
    payload["reps"]["value"] = 0
    record = normalize("forge", payload)
    assert record.measurements[0].value is None
    assert record.measurements[0].quality == Quality.MISSING
    assert record.measurements[1].value == 0
    assert record.measurements[1].quality == Quality.MEASURED


def test_duplicate_signal_and_fractional_reps():
    payload = load("pulse")
    payload["signals"][1] = deepcopy(payload["signals"][0])
    with pytest.raises(ValueError):
        normalize("pulse", payload)
    strength = load("forge")[0]
    strength["reps"]["value"] = 5.5
    with pytest.raises(ValueError):
        normalize("forge", strength)


def test_tombstone_cannot_carry_measurements():
    payload = load("forge")[0]
    payload["removed"] = True
    with pytest.raises(ValueError):
        normalize("forge", payload)
