"""
LOAD TEST - collaudo di carico sul proxy NIDS (127.0.0.1:5000)

Ogni thread usa un MITTENTE diverso (pescato da MAPPA_CHIAVI), cosi' il
contatore "seq" di ciascuno e' indipendente e non si rischiano falsi
rifiuti per "replay" dovuti solo all'ordine di arrivo in parallelo.
"""

import socket
import json
import time
import threading
from firma import costruisci_messaggio, MAPPA_CHIAVI

HOST = "127.0.0.1"
PORT = 5000

TARGET = "cabina_residenziale"   # nodo reale su cui agire
AZIONE = "SET_VOLTAGE"
VALORE = "20000"

NUM_THREAD = 5
GIRI = 10

# Un mittente diverso per ogni thread (il primo NUM_THREAD della mappa)
MITTENTI = list(MAPPA_CHIAVI.keys())[:NUM_THREAD]

# Frasi che indicano un rifiuto esplicito del PROXY (prima di arrivare al Twin)
MARKER_RIFIUTO_PROXY = ("[!] ERRORE", "BLOCCO", "rifiutata", "droppato", "terminata")


def classifica_risposta(risposta_bytes):
    """
    Ritorna 'INVIATO' se il Twin ha risposto con status SUCCESS,
    'BLOCCATO' per qualunque altro esito riconoscibile (rifiuto del
    proxy o errore del Twin), None se la risposta non e' interpretabile.
    """
    if not risposta_bytes:
        return None
    testo = risposta_bytes.decode("utf-8", errors="replace")

    if any(marker in testo for marker in MARKER_RIFIUTO_PROXY):
        return "BLOCCATO"

    try:
        dati = json.loads(testo)
    except ValueError:
        return None

    if isinstance(dati, dict):
        if dati.get("status") == "SUCCESS":
            return "INVIATO"
        if dati.get("status") == "ERROR":
            return "BLOCCATO"
    return None


def invia_richieste(giri, mittente):
    inviati = 0
    bloccati = 0
    rifiutati = 0
    timeouts = 0
    errori = 0

    for _ in range(giri):
        messaggio = costruisci_messaggio(mittente, target=TARGET, azione=AZIONE, valore=VALORE)
        dati = (json.dumps(messaggio) + "\n").encode("utf-8")

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(5)
        try:
            sock.connect((HOST, PORT))
            sock.sendall(dati)
            risposta = sock.recv(1024)
            esito = classifica_risposta(risposta)
            if esito == "INVIATO":
                inviati += 1
            else:
                bloccati += 1
        except ConnectionRefusedError:
            rifiutati += 1
        except socket.timeout:
            timeouts += 1
        except OSError:
            errori += 1
        finally:
            sock.close()

    return inviati, bloccati, rifiutati, timeouts, errori


def lavoratore(numero, giri, risultati):
    mittente = MITTENTI[numero]
    risultati[numero] = invia_richieste(giri, mittente)


def main():
    risultati = [None] * NUM_THREAD
    thread = []

    print(f"[*] Avvio load test: {NUM_THREAD} thread x {GIRI} richieste = {NUM_THREAD * GIRI} totali")
    print(f"[*] Mittenti usati: {MITTENTI}")
    inizio = time.time()

    for n in range(NUM_THREAD):
        t = threading.Thread(target=lavoratore, args=(n, GIRI, risultati))
        t.start()
        thread.append(t)

    for t in thread:
        t.join()

    durata = time.time() - inizio

    inviati = sum(r[0] for r in risultati)
    bloccati = sum(r[1] for r in risultati)
    rifiutati = sum(r[2] for r in risultati)
    timeouts = sum(r[3] for r in risultati)
    errori = sum(r[4] for r in risultati)
    totale = inviati + bloccati + rifiutati + timeouts + errori

    print("\n===== REPORT LOAD TEST =====")
    print(f"Thread                : {NUM_THREAD}")
    print(f"Totale tentativi      : {totale}")
    print(f"  Inviati (SUCCESS)   : {inviati}")
    print(f"  Bloccati (proxy/Twin): {bloccati}")
    print(f"  Rifiutati (TCP)     : {rifiutati}")
    print(f"  Timeout             : {timeouts}")
    print(f"  Altri errori        : {errori}")
    print(f"Durata (secondi)      : {durata:.3f}")
    if durata > 0:
        print(f"Richieste al secondo  : {totale / durata:.1f}")


if __name__ == "__main__":
    main()