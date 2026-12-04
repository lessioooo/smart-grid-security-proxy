"""
EDGE-CASE LOGIC TEST - collaudo della logica di stato sul proxy NIDS (127.0.0.1:5000)

Formato messaggio attuale (confermato dal gruppo):
{
    "mittente": "...",
    "target": "...",
    "azione": "...",
    "valore": "...",
    "timestamp": "1731581400.0",   <- stringa, non numero
    "seq": 1,                       <- numero intero
    "firma": "..."                  <- firma calcolata con la chiave segreta
}

NOTA SULLA FIRMA: senza la chiave segreta non possiamo calcolare una
firma valida (ed è corretto che sia così: il tester esterno non deve
averla). Qui mandiamo un placeholder ("firmaProva") per vedere se il
sistema la verifica davvero o se la ignora - è un test di sicurezza
valido in sé: una firma non valida DEVE essere rifiutata.
"""

import socket
import json
import time

HOST = "127.0.0.1"
PORT = 5000

MITTENTE = "cabina_residenziale"   # <-- il mittente che ti ha dato il tuo amico
FIRMA_PLACEHOLDER = "firmaProva"    # firma finta: senza la chiave non possiamo farne una vera

RANGE = {
    "SET_FREQUENCY": (49.5, 50.5),
    "SET_VOLTAGE": (18000, 22000),
    "SET_ACTIVE_POWER": (0, 500),
    "TRIP_BREAKER": (0, 1),
}

_contatore_seq = 0


def prossimo_seq():
    global _contatore_seq
    _contatore_seq += 1
    return _contatore_seq


def timestamp_attuale():
    """Timestamp attuale nello stesso formato dell'esempio: stringa con un decimale."""
    return str(round(time.time(), 1))


def costruisci_messaggio(target, azione, valore, seq=None, timestamp=None, firma=None):
    return {
        "mittente": MITTENTE,
        "target": target,
        "azione": azione,
        "valore": str(valore),
        "timestamp": timestamp if timestamp is not None else timestamp_attuale(),
        "seq": seq if seq is not None else prossimo_seq(),
        "firma": firma if firma is not None else FIRMA_PLACEHOLDER,
    }


def invia(messaggio, timeout=3):
    dati = (json.dumps(messaggio) + "\n").encode("utf-8")
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect((HOST, PORT))
        sock.sendall(dati)
        risposta = sock.recv(1024)
        return risposta.decode("utf-8", errors="replace") if risposta else None
    except OSError as e:
        return f"ERRORE DI RETE: {e}"
    finally:
        sock.close()
        time.sleep(1.1)  # supera il RATE_LIMIT (1s) tra un invio e l'altro


def accettato(risposta):
    return risposta is not None and "Risposta dal plant" in risposta


def stampa_esito(etichetta, risposta):
    esito = "ACCETTATO" if accettato(risposta) else "BLOCCATO"
    testo = risposta if risposta is not None else "(nessuna risposta)"
    print(f"[{esito:10}] {etichetta}")
    print(f"             -> {testo}")


# ======================================================================
# PARTE 0: la firma viene verificata davvero?
# ======================================================================

def test_firma():
    print("--- PARTE 0: verifica se la firma placeholder viene controllata ---")
    r = invia(costruisci_messaggio("nodo1", "SET_VOLTAGE", 20000))
    stampa_esito(f"Messaggio con firma finta ('{FIRMA_PLACEHOLDER}')", r)
    if accettato(r):
        print("  !! ATTENZIONE: una firma chiaramente finta e' stata accettata. La firma potrebbe non essere verificata.")
    else:
        print("  OK: la firma finta e' stata respinta (comportamento atteso, ma blocca anche il resto dei test).")


# ======================================================================
# PARTE 1: valori ESATTAMENTE al limite di ogni range
# ======================================================================

def test_confini():
    print("\n--- PARTE 1: valori al confine di ogni range ---")
    for azione, (minimo, massimo) in RANGE.items():
        passo = 0.1 if isinstance(minimo, float) else 1
        casi = [
            ("appena sotto il minimo", minimo - passo),
            ("al minimo esatto", minimo),
            ("al massimo esatto", massimo),
            ("appena sopra il massimo", massimo + passo),
        ]
        for descrizione, valore in casi:
            messaggio = costruisci_messaggio("nodo1", azione, valore)
            risposta = invia(messaggio)
            stampa_esito(f"{azione} - {descrizione} (valore={valore})", risposta)


# ======================================================================
# PARTE 2: sequenze logicamente sospette
# ======================================================================

def test_sequenze():
    print("\n--- PARTE 2: sequenze logiche sospette ---")

    print("Caso A: TRIP_BREAKER=1 seguito da SET_VOLTAGE sullo stesso nodo")
    r1 = invia(costruisci_messaggio("nodo1", "TRIP_BREAKER", 1))
    stampa_esito("1) Apro interruttore nodo1", r1)
    r2 = invia(costruisci_messaggio("nodo1", "SET_VOLTAGE", 20000))
    stampa_esito("2) Imposto tensione su nodo1 scollegato", r2)

    print("\nCaso B: flapping dell'interruttore (apri/chiudi x6 di fila)")
    for i in range(6):
        valore = 1 if i % 2 == 0 else 0
        r = invia(costruisci_messaggio("nodo1", "TRIP_BREAKER", valore))
        stampa_esito(f"giro {i+1}: TRIP_BREAKER={valore}", r)

    print("\nCaso C: stesso valore ripetuto 5 volte (seq/timestamp diversi ogni volta, come sarebbe normale)")
    for i in range(5):
        r = invia(costruisci_messaggio("nodo1", "SET_FREQUENCY", 50.0))
        stampa_esito(f"ripetizione {i+1}: SET_FREQUENCY=50.0", r)

    print("\nCaso D: REPLAY ATTACK - rimando ESATTAMENTE lo stesso messaggio (stesso seq/timestamp/firma) due volte")
    seq_fisso = prossimo_seq()
    ts_fisso = timestamp_attuale()
    messaggio_replay = costruisci_messaggio("nodo1", "SET_VOLTAGE", 20000, seq=seq_fisso, timestamp=ts_fisso)
    r1 = invia(messaggio_replay)
    stampa_esito("1) Primo invio del messaggio", r1)
    r2 = invia(messaggio_replay)  # stesso identico messaggio, rimandato tale e quale
    stampa_esito("2) Stesso identico messaggio rimandato (replay)", r2)
    if accettato(r1) and accettato(r2):
        print("  !! Il sistema ha accettato DUE VOLTE lo stesso messaggio: nessuna protezione anti-replay reale.")
    elif accettato(r1) and not accettato(r2):
        print("  OK: il secondo invio (replay) e' stato bloccato correttamente.")
    else:
        print("  Non conclusivo: anche il primo invio e' stato bloccato (probabilmente per via della firma finta).")


def main():
    print(f"[*] Mittente usato per questo test: {MITTENTE}\n")
    test_firma()
    test_confini()
    test_sequenze()
    print("\n===== FINE EDGE-CASE LOGIC TEST =====")


if __name__ == "__main__":
    main()