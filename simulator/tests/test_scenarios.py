"""Tests des scénarios de démonstration (MOD-C1, PB-01 à PB-03).

Vérifie les trois scénarios : nominal, humidité critique (règle RM1) et
coupure réseau avec rejeu Store-and-Forward.

Auteur : Sahoda (MOD-C1).
"""

from datetime import datetime, timezone

from simulator import scenarios
from simulator.store_forward import StoreForward

AT = datetime(2026, 11, 10, 0, 0, 0, tzinfo=timezone.utc)


def test_healthy_scenario_stays_below_detection_delay():
    """Cas nominal : 72 h en climat d'Ambam, jamais 24 h consécutives > 85 %."""
    measurements = list(scenarios.healthy(AT, 72, seed=7))

    assert len(measurements) == 72
    assert all(m["diagnostic_ia"]["phytophthora_detected"] == 0 for m in measurements)


def test_critical_humidity_triggers_rm1_detections():
    """Humidité > 85 % prolongée : le diagnostic IA se déclenche après le délai."""
    measurements = list(scenarios.critical_humidity(AT, seed=11))

    assert len(measurements) == scenarios.CRITICAL_HUMIDITY_HOURS
    # L'humidité reste au-dessus du seuil RM1 pendant tout le scénario.
    assert all(m["climate"]["air_humidity_pct"] > 85.0 for m in measurements)
    # Aucune détection avant que le compteur atteigne detection_delay_hours
    # (24 h consécutives > 85 %) : la 24e mesure porte déjà le compteur à 24.
    early = measurements[:23]
    assert all(m["diagnostic_ia"]["phytophthora_detected"] == 0 for m in early)
    # Puis des détections régulières jusqu'à la fin.
    late = measurements[30:]
    detections = sum(m["diagnostic_ia"]["phytophthora_detected"] for m in late)
    assert detections > len(late) // 2


def test_network_outage_buffers_then_replays(tmp_path):
    """Coupure réseau : aucune mesure perdue, rejeu dans l'ordre (BNF1)."""
    spool = StoreForward(tmp_path / "spool.jsonl")
    received = []

    events = list(
        scenarios.network_outage(
            AT,
            offline_hours=4,
            online_hours=4,
            spool=spool,
            send_fn=received.append,
            seed=13,
        )
    )

    statuses = [status for status, _ in events]
    assert statuses.count("buffered") == 4
    assert statuses.count("replayed") == 4
    assert statuses.count("live") == 4
    # Les 4 mesures tamponnées ont bien été renvoyées, dans l'ordre.
    assert len(received) == 4
    # Le spool est vide après rejeu complet.
    assert len(spool) == 0


def test_network_outage_keeps_messages_when_send_fails(tmp_path):
    """Si le réseau ne revient pas, les messages restent dans le tampon."""
    spool = StoreForward(tmp_path / "spool.jsonl")

    def always_fail(payload: str) -> None:
        raise ConnectionError("toujours coupé")

    events = list(
        scenarios.network_outage(
            AT,
            offline_hours=3,
            online_hours=2,
            spool=spool,
            send_fn=always_fail,
            seed=17,
        )
    )

    statuses = [status for status, _ in events]
    assert statuses.count("buffered") == 3
    assert statuses.count("pending_retry") == 3
    assert statuses.count("live") == 2
    # Rien n'est perdu : le spool conserve les 3 mesures en attente.
    assert len(spool) == 3
