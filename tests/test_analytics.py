from copy import deepcopy

from engine.bootstrap import load
from engine.services.analytics import Analytics


def test_measured_only_and_provenance(send, summary, repo):
    for i, payload in enumerate(load("forge")):
        send(payload, f"s{i}")
    send(load("stride"), "stride", "stride")
    send(load("pulse"), "pulse", "pulse")
    result = summary()
    assert result.volume_load_kg_reps == 2400
    assert result.mean_bar_velocity_m_s == 0.55
    assert result.peak_bar_velocity_m_s == 0.6
    assert result.average_power_w == 240
    assert result.duration_s == 2700
    assert result.quality_counts == {"measured": 11, "estimated": 1, "missing": 0}
    assert len(result.provenance["volume_load"]) == 3
    assert len(result.provenance["mean_bar_velocity"]) == 2
    assert result.provenance["peak_bar_velocity"][0].record == "set-1"
    assert result.provenance["duration"][0].provider == "pulse"
    views = Analytics(repo).measurements("demo", "session-01")
    power = [v for v in views if v.measurement.metric == "power"]
    assert len(power) == 2
    assert [(v.provider, v.authoritative) for v in power] == [("pulse", False), ("stride", True)]


def test_authority_prevents_incompatible_device_and_protocol(send, summary):
    payload = load("forge")[0]
    send(payload)
    send(payload | {"set_id": "alternate-device", "device": "rack-2"}, "alt1")
    send(payload | {"set_id": "alternate-method", "protocol": "peak-eccentric"}, "alt2")
    pulse = load("pulse")
    pulse["signals"][1]["quality"] = "measured"
    send(pulse, "pulse", "pulse")
    result = summary()
    assert result.volume_load_kg_reps == 800
    assert result.mean_bar_velocity_m_s == 0.6
    assert result.average_power_w is None
    assert result.excluded_measurements == 7


def test_missing_estimated_incomplete_volume_and_zero(send, summary):
    payload = load("forge")[0]
    del payload["load"]
    payload["velocity"]["quality"] = "estimated"
    send(payload)
    result = summary()
    assert result.volume_load_kg_reps is None
    assert result.mean_bar_velocity_m_s is None
    assert result.volume_sets_incomplete == 1
    assert result.quality_counts == {"measured": 1, "estimated": 1, "missing": 1}
    assert result.completeness == 0.666666667
    corrected = deepcopy(payload)
    corrected["version"] = 2
    corrected["load"] = {"value": 0, "unit": "kg", "quality": "measured"}
    send(corrected, "d2")
    assert summary().volume_load_kg_reps == 0
    assert summary().provenance["volume_load"][0].revision == 2


def test_equal_record_weight_and_max_duration(send, summary):
    stride = load("stride")
    send(stride, "s1", "stride")
    stride["activity"]["id"] = "second-sample"
    stride["statistics"]["watts"]["value"] = 0.36
    send(stride, "s2", "stride")
    pulse = load("pulse")
    send(pulse, "p1", "pulse")
    pulse["sample_key"] = "second-window"
    pulse["signals"][2]["value"] = 1800000
    send(pulse, "p2", "pulse")
    assert summary().average_power_w == 300
    assert summary().duration_s == 2700
    assert len(summary().provenance["duration"]) == 1
