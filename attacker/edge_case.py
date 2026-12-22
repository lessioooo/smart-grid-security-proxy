"""
EDGE-CASE LOGIC TEST - collaudo della logica di stato sul proxy NIDS (127.0.0.1:5000)

Il proxy inoltra la risposta del Twin, che e' un JSON con un campo
"status" ("SUCCESS" o "ERROR"), non piu' il testo "Risposta dal plant".
accettato() ora legge davvero quel campo.
"""

import os
import socket
import json
import time
from firma import costruisci_messaggio, prossimo_seq, timestamp_attuale

HOST = os.getenv("PROXY_HOST", "127.0.0.1")
PORT = int(os.getenv("PROXY_PORT", 5000))

MITTENTE = "cabina_residenziale"
NODO_DI_PROVA = "cabina_residenziale"   # nodo reale, non "nodo1"

RANGE = {
    "SET_FREQUENCY": (49.5, 50.5),
    "SET_VOLTAGE": (18000, 22000),
    "SET_ACTIVE_POWER": (0, 500),
    "TRIP_BREAKER": (0, 1),
}


def invia(messaggio, timeout=3):
    dati = (json.dumps(messaggio) + "\n").encode("utf-8")
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect((HOST, PORT))
        sock.sendall(dati)
        risposta = sock.recv(4096)
        return risposta.decode("utf-8", errors="replace") if risposta else None
    except OSError as e:
        return f"ERRORE DI RETE: {e}"
    finally:
        sock.close()
        time.sleep(1.1)  # supera il RATE_LIMIT (1s) tra un invio e l'altro


def accettato(risposta):
    """
    True solo se il Twin ha risposto con status SUCCESS. Il proxy puo'
    rispondere anche con del testo semplice (rifiuti suoi, non JSON):
    in quel caso json.loads fallisce e consideriamo il messaggio non
    accettato.
    """
    if not risposta:
        return False
    try:
        dati = json.loads(risposta)
    except ValueError:
        return False
    return isinstance(dati, dict) and dati.get("status") == "SUCCESS"


def stampa_esito(etichetta, risposta):
    esito = "ACCETTATO" if accettato(risposta) else "BLOCCATO"
    testo = risposta if risposta is not None else "(nessuna risposta)"
    print(f"[{esito:10}] {etichetta}")
    print(f"             -> {testo}")


# ======================================================================
# PARTE 0: sanity check sulla firma
# ======================================================================

def test_sanita_firma():
    print("--- PARTE 0: sanity check sulla firma ---")

    msg_sbagliato = costruisci_messaggio(
        MITTENTE, target=NODO_DI_PROVA, azione="SET_VOLTAGE", valore="20000",
        firma_forzata="firmaSbagliataApposta",
    )
    r = invia(msg_sbagliato)
    stampa_esito("Messaggio con firma SBAGLIATA apposta", r)
    if accettato(r):
        print("  !! GRAVISSIMO: una firma sbagliata e' stata accettata.")
    else:
        print("  OK: la firma sbagliata e' stata respinta, come deve essere.")

    msg_corretto = costruisci_messaggio(
        MITTENTE, target=NODO_DI_PROVA, azione="SET_VOLTAGE", valore="20000",
    )
    r = invia(msg_corretto)
    stampa_esito("Messaggio con firma CALCOLATA CORRETTAMENTE", r)
    if accettato(r):
        print("  OK: con la chiave giusta, il messaggio valido passa. Possiamo procedere con gli altri test.")
    else:
        print("  !! PROBLEMA: anche con la firma corretta il messaggio e' bloccato.")
        print("     Controlla MITTENTE/NODO_DI_PROVA e la sincronizzazione dell'orologio.")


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
            messaggio = costruisci_messaggio(MITTENTE, target=NODO_DI_PROVA, azione=azione, valore=str(valore))
            risposta = invia(messaggio)
            stampa_esito(f"{azione} - {descrizione} (valore={valore})", risposta)


# ======================================================================
# PARTE 2: sequenze logicamente sospette
# ======================================================================

def test_sequenze():
    print("\n--- PARTE 2: sequenze logiche sospette ---")

    print("Caso A: TRIP_BREAKER=1 seguito da SET_VOLTAGE sullo stesso nodo")
    r1 = invia(costruisci_messaggio(MITTENTE, target=NODO_DI_PROVA, azione="TRIP_BREAKER", valore="1"))
    stampa_esito("1) Apro interruttore", r1)
    r2 = invia(costruisci_messaggio(MITTENTE, target=NODO_DI_PROVA, azione="SET_VOLTAGE", valore="20000"))
    stampa_esito("2) Imposto tensione sul nodo scollegato", r2)

    print("\nCaso B: flapping dell'interruttore (apri/chiudi x6 di fila)")
    for i in range(6):
        valore = "1" if i % 2 == 0 else "0"
        r = invia(costruisci_messaggio(MITTENTE, target=NODO_DI_PROVA, azione="TRIP_BREAKER", valore=valore))
        stampa_esito(f"giro {i+1}: TRIP_BREAKER={valore}", r)

    print("\nCaso C: stesso valore ripetuto 5 volte (seq/timestamp diversi ogni volta)")
    for i in range(5):
        r = invia(costruisci_messaggio(MITTENTE, target=NODO_DI_PROVA, azione="SET_FREQUENCY", valore="50.0"))
        stampa_esito(f"ripetizione {i+1}: SET_FREQUENCY=50.0", r)

    print("\nCaso D: REPLAY ATTACK - rimando ESATTAMENTE lo stesso messaggio due volte")
    seq_fisso = prossimo_seq()
    ts_fisso = timestamp_attuale()
    messaggio_replay = costruisci_messaggio(
        MITTENTE, target=NODO_DI_PROVA, azione="SET_VOLTAGE", valore="20000",
        seq=seq_fisso, timestamp=ts_fisso,
    )
    r1 = invia(messaggio_replay)
    stampa_esito("1) Primo invio del messaggio", r1)
    r2 = invia(messaggio_replay)
    stampa_esito("2) Stesso identico messaggio rimandato (replay)", r2)
    if accettato(r1) and accettato(r2):
        print("  !! Il sistema ha accettato DUE VOLTE lo stesso messaggio: nessuna protezione anti-replay reale.")
    elif accettato(r1) and not accettato(r2):
        print("  OK: il secondo invio (replay) e' stato bloccato correttamente.")
    else:
        print("  Non conclusivo: anche il primo invio e' stato bloccato.")


# ======================================================================
# PARTE 3: protezione N-1 (ridondanza della rete)
# Sequenza: apro sottostazione_nord -> deve riuscire (una sola sottostazione
# scollegata e' tollerabile). Con il nord gia' aperto, provo ad aprire
# anche il sud -> deve essere bloccato (due sottostazioni scollegate
# insieme lascerebbero la rete senza ridondanza, rischio blackout).
# Richiudo il nord -> deve riuscire. A questo punto il sud puo' essere
# aperto da solo -> deve riuscire. Infine provo ad aprire ospedale/centrale,
# che devono restare SEMPRE bloccati per motivi di sicurezza, N-1 o no.
# ======================================================================

def test_protezione_n1():
    print("\n--- PARTE 3: protezione N-1 (ridondanza di rete) ---")

    r = invia(costruisci_messaggio(MITTENTE, target="sottostazione_nord", azione="TRIP_BREAKER", valore="1"))
    stampa_esito("1) Apro sottostazione_nord (nessun'altra sottostazione aperta)", r)
    atteso_1 = accettato(r)

    r = invia(costruisci_messaggio(MITTENTE, target="sottostazione_sud", azione="TRIP_BREAKER", valore="1"))
    stampa_esito("2) Apro sottostazione_sud MENTRE il nord e' gia' aperto", r)
    atteso_2 = not accettato(r)   # ci aspettiamo BLOCCATO

    r = invia(costruisci_messaggio(MITTENTE, target="sottostazione_nord", azione="TRIP_BREAKER", valore="0"))
    stampa_esito("3) Richiudo sottostazione_nord", r)
    atteso_3 = accettato(r)

    r = invia(costruisci_messaggio(MITTENTE, target="sottostazione_sud", azione="TRIP_BREAKER", valore="1"))
    stampa_esito("4) Ora riprovo ad aprire sottostazione_sud (nord e' richiuso)", r)
    atteso_4 = accettato(r)

    r = invia(costruisci_messaggio(MITTENTE, target="ospedale", azione="TRIP_BREAKER", valore="1"))
    stampa_esito("5) Provo ad aprire l'interruttore dell'ospedale", r)
    atteso_5 = not accettato(r)   # deve restare SEMPRE bloccato

    r = invia(costruisci_messaggio(MITTENTE, target="centrale", azione="TRIP_BREAKER", valore="1"))
    stampa_esito("6) Provo ad aprire l'interruttore della centrale", r)
    atteso_6 = not accettato(r)   # deve restare SEMPRE bloccato

    tutti_ok = all([atteso_1, atteso_2, atteso_3, atteso_4, atteso_5, atteso_6])
    print("\n  Risultato scenario N-1:", "TUTTO COME ATTESO" if tutti_ok else "COMPORTAMENTO DIVERSO DA QUELLO ATTESO")
    if not tutti_ok:
        passi = [atteso_1, atteso_2, atteso_3, atteso_4, atteso_5, atteso_6]
        for i, ok in enumerate(passi, start=1):
            if not ok:
                print(f"    -> il passo {i} non si e' comportato come previsto (vedi risposta sopra)")


def main():
    print(f"[*] Mittente usato per questo test: {MITTENTE}\n")
    test_sanita_firma()
    test_confini()
    test_sequenze()
    test_protezione_n1()
    print("\n===== FINE EDGE-CASE LOGIC TEST =====")


if __name__ == "__main__":
    main()