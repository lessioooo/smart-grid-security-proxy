"""Test di regressione del gateway: pytest core/test/test_proxy.py"""
import json
import sys
import time
from datetime import datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))


@pytest.fixture
def proxy(tmp_path, monkeypatch):
    monkeypatch.delenv("NIDS_DB", raising=False)
    monkeypatch.chdir(tmp_path)  # il database di prova finisce in una cartella temporanea
    for modulo in ("proxy", "logger"):
        sys.modules.pop(modulo, None)
    import proxy as p
    p.INCERTO_FINO = 0.0
    return p


def risposta(aperti=()):
    from topologia import NODI
    stato = {n: "APERTO" if n in aperti else "CHIUSO" for n in NODI}
    return (json.dumps({"status": "SUCCESS", "stato_nodi": stato}) + "\n").encode()


def test_plant_irraggiungibile_stato_sconosciuto(proxy, monkeypatch):
    def guasto(_):
        raise TimeoutError
    monkeypatch.setattr(proxy, "inoltra_al_plant", guasto)
    assert proxy.rileggi_stato() is None


def test_comando_senza_risposta_blocca_fino_alla_scadenza(proxy, monkeypatch):
    def guasto(_):
        raise TimeoutError
    monkeypatch.setattr(proxy, "inoltra_al_plant", guasto)
    with pytest.raises(TimeoutError):
        proxy.inoltra_comando({"target": "SOTTOSTAZIONE_NORD", "azione": "TRIP_BREAKER", "valore": 1.0})
    monkeypatch.setattr(proxy, "inoltra_al_plant", lambda _: risposta())
    assert proxy.rileggi_stato() is None          # il comando potrebbe ancora arrivare
    proxy.INCERTO_FINO = time.time() - 1
    assert proxy.rileggi_stato() is not None      # scaduto: lo stato letto e' definitivo


def test_stato_riletto_prima_di_aprire(proxy, monkeypatch):
    monkeypatch.setattr(proxy, "inoltra_al_plant", lambda _: risposta(aperti=["sottostazione_nord"]))
    assert proxy.rileggi_stato()
    assert proxy.isolerebbe_ospedale("sottostazione_sud", 1.0)


def test_scadenza_minore_del_timeout(proxy):
    assert proxy.DURATA_COMANDO < proxy.PLANT_TIMEOUT


def test_blacklist_con_intervalli(monkeypatch):
    import security_engine as s
    singoli, reti = s.analizza_blacklist("# commento\n1.10.16.0/20\n5.5.5.5\nriga rotta\n")
    monkeypatch.setattr(s, "IP_BANNATI", singoli)
    monkeypatch.setattr(s, "RETI_BANNATE", reti)
    assert s.is_ip_banned("1.10.17.9")
    assert s.is_ip_banned("5.5.5.5")
    assert not s.is_ip_banned("1.10.32.1")


def test_firme_di_base_sempre_attive(monkeypatch):
    import security_engine as s
    monkeypatch.setattr(s, "FIRME_MALEVOLE", list(s.FIRME_BASE))

    class Finta:
        status_code = 200
        text = "../../etc/shadow\n"
    monkeypatch.setattr(s.requests, "get", lambda *a, **k: Finta())
    s.load_dinamic_signatures()
    assert s.is_payload_malicious("'; DROP TABLE allarmi; --")
    assert s.is_payload_malicious("../../etc/shadow")
    assert not s.is_payload_malicious("20000")


def test_potenza_nodi_critici():
    import security_engine as s
    for nodo in ("OSPEDALE", "centrale"):
        assert s.is_potenza_critica_vietata("SET_ACTIVE_POWER", nodo, 0.0)
        assert s.is_potenza_critica_vietata("set_active_power", nodo, 9.9)
        assert not s.is_potenza_critica_vietata("SET_ACTIVE_POWER", nodo, 10.0)
        assert not s.is_potenza_critica_vietata("SET_ACTIVE_POWER", nodo, 100.0)
    assert not s.is_potenza_critica_vietata("SET_ACTIVE_POWER", "CABINA_SPORTIVA", 0.0)


def test_seq_float_rifiutato(monkeypatch):
    import security_engine as s
    monkeypatch.setenv("CHIAVE_CENTRALE", "chiave_di_test")
    ok, msg = s.is_pacchetto_autentico({
        "mittente": "centrale",
        "seq": 1000.9,
        "timestamp": time.time(),
        "azione": "SET_FREQUENCY",
        "valore": "50",
        "target": "centrale",
        "firma": "0" * 64,
    })
    assert not ok
    assert "intero" in msg.lower()


def test_orario_allarmi_con_fuso(proxy):
    import sqlite3
    import logger
    logger.log_allarme("1.2.3.4", "X", "Y", "prova")
    con = sqlite3.connect(logger.DB_PATH)
    orario = con.execute("SELECT timestamp FROM allarmi").fetchone()[0]
    con.close()
    assert datetime.fromisoformat(orario).utcoffset() is not None