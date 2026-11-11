"""Tests du tampon Store-and-Forward (MOD-C2).

Vérifie la persistance JSONL, la reprise d'envoi au retour du réseau et la
conservation des messages en échec (BNF1, BNF8).

Auteur : Sahoda (MOD-C2).
"""

import json

from simulator.store_forward import StoreForward


def test_buffer_and_pending_roundtrip(tmp_path):
    """Cas nominal : les payloads tamponnés sont relus dans l'ordre."""
    spool = StoreForward(tmp_path / "spool.jsonl")
    spool.buffer('{"a": 1}')
    spool.buffer({"b": 2})

    assert spool.pending() == ['{"a": 1}', '{"b": 2}']
    assert len(spool) == 2


def test_spool_survives_restart(tmp_path):
    """Le fichier survit à la réouverture, comme une MicroSD."""
    path = tmp_path / "spool.jsonl"
    StoreForward(path).buffer('{"a": 1}')

    reopened = StoreForward(path)
    assert reopened.pending() == ['{"a": 1}']


def test_flush_without_send_fn_keeps_everything(tmp_path):
    """Sans `send_fn` (réseau coupé), rien n'est envoyé ni perdu."""
    spool = StoreForward(tmp_path / "spool.jsonl")
    spool.buffer('{"a": 1}')
    spool.buffer('{"b": 2}')

    result = spool.flush(None)

    assert result.sent == []
    assert result.pending == ['{"a": 1}', '{"b": 2}']
    assert spool.pending() == ['{"a": 1}', '{"b": 2}']


def test_flush_sends_in_order_and_rewrites_spool(tmp_path):
    """Cas nominal : tous les messages acceptés quittent le tampon."""
    spool = StoreForward(tmp_path / "spool.jsonl")
    for i in range(3):
        spool.buffer(json.dumps({"n": i}))

    sent_order = []
    result = spool.flush(lambda payload: sent_order.append(json.loads(payload)["n"]))

    assert sent_order == [0, 1, 2]
    assert len(result.sent) == 3
    assert result.pending == []
    assert spool.pending() == []
    assert len(spool) == 0


def test_flush_keeps_failed_messages(tmp_path):
    """Cas invalide : un `send_fn` en échec conserve le message dans le spool."""
    spool = StoreForward(tmp_path / "spool.jsonl")
    spool.buffer('{"ok": true}')
    spool.buffer('{"ko": true}')

    def flaky(payload: str) -> None:
        if "ko" in payload:
            raise ConnectionError("réseau coupé")

    result = spool.flush(flaky)

    assert result.sent == ['{"ok": true}']
    assert result.pending == ['{"ko": true}']
    assert spool.pending() == ['{"ko": true}']


def test_failed_message_retried_on_next_flush(tmp_path):
    """Un message en échec est retenté à la prochaine reprise."""
    spool = StoreForward(tmp_path / "spool.jsonl")
    spool.buffer('{"n": 1}')

    spool.flush(lambda p: (_ for _ in ()).throw(TimeoutError()))
    assert len(spool) == 1

    result = spool.flush(lambda p: None)
    assert result.sent == ['{"n": 1}']
    assert len(spool) == 0
