"""
LOAD TEST - collaudo di carico sul proxy NIDS (127.0.0.1:5000)

Apre NUM_THREAD client simultanei, ognuno manda GIRI richieste JSON valide
al proxy, e misura quante vengono accettate, bloccate (rate limiting /
anomalia), rifiutate o scadute per timeout.
"""

import socket
import json
import time
import threading
from firma import costruisci_messaggio

HOST = "127.0.0.1"
PORT = 5000

MITTENTE = "cabina_residenziale"   # <-- deve essere una chiave di MAPPA_CHIAVI in firma_utils.py
TARGET = "nodo1"
AZIONE = "SET_VOLTAGE"
VALORE = "20000"

NUM_THREAD = 5
GIRI = 10


def invia_richieste(giri):
    inviati = 0
    bloccati = 0
    rifiutati = 0
    timeouts = 0
    errori = 0

    for _ in range(giri):
        messaggio = costruisci_messaggio(MITTENTE, target=TARGET, azione=AZIONE, valore=VALORE)
        dati = (json.dumps(messaggio) + "\n").encode("utf-8")

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(5)
        try:
            sock.connect((HOST, PORT))
            sock.sendall(dati)
            risposta = sock.recv(1024)
            if b"rifiutata" in risposta or b"BLOCCO" in risposta or b"droppato" in risposta or b"terminata" in risposta:
                bloccati += 1
            else:
                inviati += 1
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
    risultati[numero] = invia_richieste(giri)


def main():
    risultati = [None] * NUM_THREAD
    thread = []

    print(f"[*] Avvio load test: {NUM_THREAD} thread x {GIRI} richieste = {NUM_THREAD * GIRI} totali")
    print(f"[*] Mittente: {MITTENTE} (con firma valida)")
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
    print(f"  Inviati (accettati) : {inviati}")
    print(f"  Bloccati (rate limit/anomalia/firma): {bloccati}")
    print(f"  Rifiutati (TCP)     : {rifiutati}")
    print(f"  Timeout             : {timeouts}")
    print(f"  Altri errori        : {errori}")
    print(f"Durata (secondi)      : {durata:.3f}")
    if durata > 0:
        print(f"Richieste al secondo  : {totale / durata:.1f}")



if __name__ == "__main__":
    main()