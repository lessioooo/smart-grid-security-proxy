"""
Modulo condiviso dai tre script di collaudo (attacco.py, fuzz.py, edge_case.py).

Replica la logica di is_pacchetto_autentico() dentro security_engine.py,
cosi' i nostri messaggi risultano autentici per il proxy quando usiamo
un mittente e una chiave validi.

La chiave segreta non viene mai scritta qui dentro: viene letta a runtime
dal file .env presente sul PC (load_dotenv()), esattamente come fa il
server.
"""

import os
import time
import hmac
import hashlib
import threading
from dotenv import load_dotenv

load_dotenv()

# Stessa mappa mittente -> nome variabile d'ambiente che c'e' nel server
MAPPA_CHIAVI = {
    "ospedale": "CHIAVE_OSPEDALE_NORD",
    "centrale": "CHIAVE_CENTRALE",
    "sottostazione_nord": "CHIAVE_SOTTOSTAZIONE_NORD",
    "sottostazione_sud": "CHIAVE_SOTTOSTAZIONE_SUD",
    "cabina_residenziale": "CHIAVE_CABINA_RESIDENZIALE",
    "cabina_scolastica": "CHIAVE_CABINA_SCOLASTICA",
    "cabina_commerciale": "CHIAVE_CABINA_COMMERCIALE",
    "cabina_sportiva": "CHIAVE_CABINA_SPORTIVA",
}

# Contatore di sequenza globale, condiviso in modo sicuro tra piu' thread.
# Parte dal timestamp in millisecondi, come la console (non da 1) cosi' resta sempre crescente anche
# se riavvii lo script senza riavviare il proxy.
_seq_lock = threading.Lock()
_contatore_seq = int(time.time() * 1000)


def prossimo_seq():
    """Numero di sequenza sempre crescente, sicuro anche con piu' thread insieme."""
    global _contatore_seq
    with _seq_lock:
        _contatore_seq += 1
        return _contatore_seq


def timestamp_attuale():
    """Timestamp nel formato stringa visto nell'esempio, es. '1731581400.0'."""
    return str(round(time.time(), 1))


def calcola_firma(mittente, seq, timestamp, azione, valore, target):
    """
    Calcola l'HMAC-SHA256 esattamente come fa il server in
    is_pacchetto_autentico(). NIENTE ip_simulato: il campo non fa piu'
    parte del protocollo ne' della stringa firmata.
    """
    nome_variabile = MAPPA_CHIAVI.get(mittente)
    if nome_variabile is None:
        raise ValueError(f"Mittente '{mittente}' non presente in MAPPA_CHIAVI")

    chiave_stringa = os.getenv(nome_variabile)
    if not chiave_stringa:
        raise RuntimeError(
            f"Variabile '{nome_variabile}' non trovata nelle variabili d'ambiente. "
            f"Controlla che il .env sia nella cartella giusta e che load_dotenv() lo trovi."
        )

    chiave_bytes = chiave_stringa.encode("utf-8")
    stringa_da_firmare = f"{mittente}|{seq}|{timestamp}|{azione}|{valore}|{target}"
    return hmac.new(chiave_bytes, stringa_da_firmare.encode("utf-8"), hashlib.sha256).hexdigest()


def costruisci_messaggio(mittente, target=None, azione=None, valore=None,
                          seq=None, timestamp=None,
                          includi_target=True, includi_azione=True, includi_valore=True,
                          firma_forzata=None):
    """
    Costruisce un messaggio completo e FIRMATO CORRETTAMENTE (a meno che
    tu non passi firma_forzata, per testare apposta una firma sbagliata).

    Se includi_valore=False, il campo "valore" viene omesso dal messaggio
    finale, ma la firma viene calcolata usando "0" al suo posto, perche'
    security_engine.py legge il campo con json_data.get("valore", "0"):
    il default lato server e' "0", non None, e la firma deve combaciare
    con quello che il server ricostruisce davvero.
    """
    if seq is None:
        seq = prossimo_seq()
    if timestamp is None:
        timestamp = timestamp_attuale()

    valore_per_firma = valore if includi_valore else "0"

    if firma_forzata is not None:
        firma = firma_forzata
    else:
        firma = calcola_firma(mittente, seq, timestamp, azione, valore_per_firma, target)

    messaggio = {
        "mittente": mittente,
        "timestamp": timestamp,
        "seq": seq,
        "firma": firma,
    }
    if includi_target:
        messaggio["target"] = target
    if includi_azione:
        messaggio["azione"] = azione
    if includi_valore:
        messaggio["valore"] = valore
    return messaggio