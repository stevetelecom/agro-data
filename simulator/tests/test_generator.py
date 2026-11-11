"""Tests du générateur de mesures (MOD-C1).

Vérifie que `build_measurement` et `SensorSimulator` produisent des messages
conformes au contrat d'échange (`docs/CONTRAT_JSON.md` §3) et rejettent les
valeurs hors bornes avant tout envoi à l'API.

Auteur : Sahoda (MOD-C1).
"""

from datetime import datetime, timedelta, timezone

import pytest

from simulator.generator import (
    ClimateProfile,
    SensorSimulator,
    build_measurement,
    generate_hourly,
    to_json,
)

AT = datetime(2026, 11, 10, 12, 0, 0, tzinfo=timezone.utc)


def test_build_measurement_matches_contract():
    """Cas nominal : le message a exactement la structure du contrat §3.1."""
    measurement = build_measurement(
        at=AT,
        temperature_c=27.44,
        air_humidity_pct=88.25,
        soil_humidity_pct=61.04,
        phytophthora_detected=0,
        confidence=0.934,
        geo_enc="lat:2.383,lon:11.283",
    )

    assert set(measurement) == {"device_id", "timestamp", "climate", "diagnostic_ia", "geo_enc"}
    assert set(measurement["climate"]) == {
        "temperature_c",
        "air_humidity_pct",
        "soil_humidity_pct",
    }
    assert set(measurement["diagnostic_ia"]) == {"phytophthora_detected", "confidence"}
    assert measurement["timestamp"] == int(AT.timestamp())
    assert isinstance(measurement["timestamp"], int)
    # Arrondis du contrat : 1 décimale pour le climat, 2 pour la confiance.
    assert measurement["climate"]["temperature_c"] == 27.4
    assert measurement["climate"]["air_humidity_pct"] == 88.2
    assert measurement["climate"]["soil_humidity_pct"] == 61.0
    assert measurement["diagnostic_ia"]["confidence"] == 0.93


def test_build_measurement_rejects_out_of_range():
    """Cas invalide : toute valeur hors bornes du contrat lève ValueError."""
    base = dict(
        at=AT,
        temperature_c=27.0,
        air_humidity_pct=80.0,
        soil_humidity_pct=60.0,
        phytophthora_detected=0,
        confidence=0.9,
    )
    with pytest.raises(ValueError):
        build_measurement(**{**base, "temperature_c": 60.0})
    with pytest.raises(ValueError):
        build_measurement(**{**base, "air_humidity_pct": 140.0})
    with pytest.raises(ValueError):
        build_measurement(**{**base, "soil_humidity_pct": -1.0})
    with pytest.raises(ValueError):
        build_measurement(**{**base, "confidence": 1.5})
    with pytest.raises(ValueError):
        build_measurement(**{**base, "phytophthora_detected": 2})
    with pytest.raises(ValueError):
        build_measurement(**{**base, "device_id": ""})
    with pytest.raises(ValueError):
        build_measurement(**{**base, "geo_enc": "x" * 1025})


def test_to_json_produces_utf8_body():
    """`to_json` sérialise en JSON UTF-8 prêt pour POST /measurements."""
    payload = to_json(build_measurement(
        at=AT,
        temperature_c=25.0,
        air_humidity_pct=70.0,
        soil_humidity_pct=50.0,
        phytophthora_detected=1,
        confidence=0.8,
    ))
    assert '"device_id": "AMB-P001"' in payload
    assert payload.encode("utf-8")


def test_hourly_aligns_on_full_hours():
    """Les mesures horaires sont alignées sur l'heure pile UTC."""
    start = datetime(2026, 11, 10, 12, 34, 56, tzinfo=timezone.utc)
    measurements = list(SensorSimulator(seed=1).hourly(start, 3))

    assert len(measurements) == 3
    timestamps = [m["timestamp"] for m in measurements]
    assert timestamps == sorted(timestamps)
    assert all(ts % 3600 == 0 for ts in timestamps)
    assert timestamps[1] - timestamps[0] == 3600
    assert timestamps[2] - timestamps[1] == 3600


def test_generate_hourly_is_deterministic_with_seed():
    """Même graine = même série : indispensable pour rejouer la démo."""
    first = list(generate_hourly(AT, 24, seed=42))
    second = list(generate_hourly(AT, 24, seed=42))
    assert first == second


def test_sensor_simulator_stays_within_contract_bounds():
    """Sur 72 h, aucune mesure ne sort des plages physiques du contrat."""
    simulator = SensorSimulator(seed=3)
    for measurement in simulator.hourly(AT, 72):
        climate = measurement["climate"]
        assert -10.0 <= climate["temperature_c"] <= 55.0
        assert 0.0 <= climate["air_humidity_pct"] <= 100.0
        assert 0.0 <= climate["soil_humidity_pct"] <= 100.0
        assert measurement["diagnostic_ia"]["phytophthora_detected"] in (0, 1)
        assert 0.0 <= measurement["diagnostic_ia"]["confidence"] <= 1.0


def test_soil_humidity_follows_air_with_inertia():
    """L'humidité du sol réagit à l'air sans sauts brusques (lissage)."""
    simulator = SensorSimulator(seed=5)
    measurements = list(simulator.hourly(AT, 48))
    soils = [m["climate"]["soil_humidity_pct"] for m in measurements]
    # Le sol ne peut pas varier de plus de quelques points d'une heure à l'autre.
    assert all(abs(b - a) <= 5.0 for a, b in zip(soils, soils[1:]))


def test_invalid_climate_profile_rejected():
    """Un profil climatique incohérent est refusé à la construction."""
    with pytest.raises(ValueError):
        ClimateProfile(air_humidity_mean_pct=120.0)
    with pytest.raises(ValueError):
        ClimateProfile(soil_smoothing=1.5)
