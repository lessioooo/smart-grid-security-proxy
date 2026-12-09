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
# Parte dal timestamp attuale (non da 1) cosi' resta sempre crescente anche
# se riavvii lo script senza riavviare il proxy (il server ricorda l'ultimo
# "seq" visto per ogni mittente, in memoria, finche' non lo riavvii tu).
_seq_lock = threading.Lock()
_contatore_seq = int(time.time())


def prossimo_seq():
    """Numero di sequenza sempre crescente, sicuro anche con piu' thread insieme."""
    global _contatore_seq
    with _seq_lock:
        _contatore_seq += 1
        return _contatore_seq


def timestamp_attuale():
    """Timestamp nel formato stringa visto nell'esempio, es. '1731581400.0'."""
    return str(round(time.time(), 1))


def calcola_firma(mittente, seq, timestamp, azione, valore, target, ip_simulato=None):
    """
    Calcola l'HMAC-SHA256 esattamente come fa il server in
    is_pacchetto_autentico(). I parametri possono essere None: il server
    li legge con .get() senza default, quindi un campo assente diventa
    None anche li', e la stringa deve combaciare carattere per carattere.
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
    stringa_da_firmare = f"{mittente}|{seq}|{timestamp}|{azione}|{valore}|{target}|{ip_simulato}"
    return hmac.new(chiave_bytes, stringa_da_firmare.encode("utf-8"), hashlib.sha256).hexdigest()


def costruisci_messaggio(mittente, target=None, azione=None, valore=None,
                          seq=None, timestamp=None, ip_simulato=None,
                          includi_target=True, includi_azione=True, includi_valore=True,
                          firma_forzata=None):
    """
    Costruisce un messaggio completo e FIRMATO CORRETTAMENTE (a meno che
    tu non passi firma_forzata, per testare apposta una firma sbagliata).

    I flag includi_* permettono di omettere un campo dal messaggio finale
    (per testare "campi mancanti"), pur calcolando la firma SENZA quel
    campo (cioe' con quel valore = None), esattamente come farebbe il
    server leggendo un pacchetto a cui manca davvero quel campo.
    """
    if seq is None:
        seq = prossimo_seq()
    if timestamp is None:
        timestamp = timestamp_attuale()

    if firma_forzata is not None:
        firma = firma_forzata
    else:
        firma = calcola_firma(mittente, seq, timestamp, azione, valore, target, ip_simulato)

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