"""
LOAD TEST - collaudo di carico sul proxy NIDS

I thread ruotano sugli 8 mittenti di MAPPA_CHIAVI. Con piu' di 8 thread
piu' lavoratori condividono lo stesso mittente (in scenari multi-IP senza
rate limit puo' quindi scattare un rifiuto seq fuori ordine).
"""

import argparse
import os
import socket
import json
import time
import threading
from firma import costruisci_messaggio, MAPPA_CHIAVI

HOST = os.getenv("PROXY_HOST", "127.0.0.1")
PORT = int(os.getenv("PROXY_PORT", 5000))

TARGET = "cabina_residenziale"   # nodo reale su cui agire
AZIONE = "SET_VOLTAGE"
VALORE = "20000"

# I mittenti sono 8: con piu' thread vengono riusati a rotazione
MITTENTI = list(MAPPA_CHIAVI.keys())

# Frasi che indicano un rifiuto esplicito del PROXY (fallback per risposte non JSON)
MARKER_RIFIUTO_PROXY = ("[!] ERRORE", "BLOCCO", "rifiutata", "droppato", "terminata")


def classifica_risposta(risposta_bytes):
    """
    Ritorna 'INVIATO' se il Twin ha risposto con status SUCCESS,
    'BLOCCATO' per qualunque rifiuto esplicito (JSON ERROR o marker legacy),
    None se la risposta e' vuota o non interpretabile.
    """
    if not risposta_bytes:
        return None
    testo = risposta_bytes.decode("utf-8", errors="replace").strip()
    if not testo:
        return None

    try:
        dati = json.loads(testo)
    except ValueError:
        if any(marker in testo for marker in MARKER_RIFIUTO_PROXY):
            return "BLOCCATO"
        return None

    if isinstance(dati, dict):
        if dati.get("status") == "SUCCESS":
            return "INVIATO"
        if dati.get("status") == "ERROR":
            return "BLOCCATO"
    return None


def ricevi_risposta(sock):
    """Legge fino all'a capo: una sola recv(1024) puo' troncare la risposta del Twin."""
    dati = b""
    while b"\n" not in dati and len(dati) < 8192:
        pezzo = sock.recv(4096)
        if not pezzo:
            break
        dati += pezzo
    return dati


def invia_richieste(giri, mittente, timeout, latenze):
    inviati = 0
    bloccati = 0
    rifiutati = 0
    timeouts = 0
    errori = 0

    for _ in range(giri):
        messaggio = costruisci_messaggio(mittente, target=TARGET, azione=AZIONE, valore=VALORE)
        dati = (json.dumps(messaggio) + "\n").encode("utf-8")

        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        inizio = time.perf_counter()
        try:
            sock.connect((HOST, PORT))
            sock.sendall(dati)
            risposta = ricevi_risposta(sock)
            durata_ms = (time.perf_counter() - inizio) * 1000
            esito = classifica_risposta(risposta)
            if esito == "INVIATO":
                inviati += 1
                latenze.append(durata_ms)
            elif esito == "BLOCCATO":
                bloccati += 1
                latenze.append(durata_ms)
            else:
                errori += 1
        except ConnectionRefusedError:
            rifiutati += 1
        except socket.timeout:
            timeouts += 1
        except OSError:
            errori += 1
        finally:
            sock.close()

    return inviati, bloccati, rifiutati, timeouts, errori


def lavoratore(numero, giri, timeout, risultati, latenze):
    mittente = MITTENTI[numero % len(MITTENTI)]
    risultati[numero] = invia_richieste(giri, mittente, timeout, latenze[numero])


def main():
    parser = argparse.ArgumentParser(description="Test di carico sul gateway")
    parser.add_argument("--thread", type=int, default=50)
    parser.add_argument("--giri", type=int, default=10)
    parser.add_argument("--timeout", type=float, default=5.0)
    arg = parser.parse_args()
    NUM_THREAD, GIRI = arg.thread, arg.giri

    risultati = [None] * NUM_THREAD
    latenze = [[] for _ in range(NUM_THREAD)]
    thread = []

    print(f"[*] Avvio load test: {NUM_THREAD} thread x {GIRI} richieste = {NUM_THREAD * GIRI} totali")
    print(f"[*] Mittenti usati: {MITTENTI}")
    inizio = time.time()

    for n in range(NUM_THREAD):
        t = threading.Thread(target=lavoratore, args=(n, GIRI, arg.timeout, risultati, latenze))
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
    tutte = sorted(x for gruppo in latenze for x in gruppo)
    if tutte:
        print(f"Latenza media (ms)    : {sum(tutte) / len(tutte):.1f}")
        print(f"Latenza p99 (ms)      : {tutte[int(len(tutte) * 0.99)]:.1f}")
    if durata > 0:
        print(f"Richieste al secondo  : {totale / durata:.1f}")


if __name__ == "__main__":
    main()