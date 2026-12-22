import hashlib
import hmac
import json
import os
import socket
import time
import urllib.request

from dotenv import load_dotenv

load_dotenv()

# Indirizzi configurabili (default: tutto in locale)
PROXY_HOST = os.getenv("PROXY_HOST", "127.0.0.1")
PROXY_PORT = int(os.getenv("PROXY_PORT", 5000))
DASHBOARD_URL = os.getenv("DASHBOARD_URL", "http://127.0.0.1:8000")
MITTENTE = "centrale"
CHIAVE = os.getenv("CHIAVE_CENTRALE")
# Comandi disponibili nel menu.
COMANDI = {
    "1": {"descrizione": "Frequenza centrale a 50 Hz",
          "target": "centrale", "azione": "SET_FREQUENCY", "valore": "50"},
    "2": {"descrizione": "Potenza sottostazione nord a 300",
          "target": "sottostazione_nord", "azione": "SET_ACTIVE_POWER", "valore": "300"},
    "3": {"descrizione": "Trip interruttore cabina residenziale",
          "target": "cabina_residenziale", "azione": "TRIP_BREAKER", "valore": "1"},
    "4": {"descrizione": "[TEST] Trip interruttore OSPEDALE (deve essere bloccato)",
          "target": "ospedale", "azione": "TRIP_BREAKER", "valore": "1"},
    "5": {"descrizione": "Ricollega cabina residenziale",
          "target": "cabina_residenziale", "azione": "TRIP_BREAKER", "valore": "0"},
    "6": {"descrizione": "[TEST] Stacca sottostazione nord",
          "target": "sottostazione_nord", "azione": "TRIP_BREAKER", "valore": "1"},
    "7": {"descrizione": "[TEST] Stacca sottostazione sud",
          "target": "sottostazione_sud", "azione": "TRIP_BREAKER", "valore": "1"},
    "8": {"descrizione": "Ricollega sottostazione nord",
          "target": "sottostazione_nord", "azione": "TRIP_BREAKER", "valore": "0"},
    "9": {"descrizione": "Ricollega sottostazione sud",
          "target": "sottostazione_sud", "azione": "TRIP_BREAKER", "valore": "0"},
}


def mostra_menu():
    print("\n=== ADMIN CONSOLE SCADA ===")
    for tasto, comando in COMANDI.items():
        print(f"{tasto}. {comando['descrizione']}")
    print("0. Esci")


def firma_comando(comando, chiave):
    stringa = (f"{comando['mittente']}|{comando['seq']}|{comando['timestamp']}|"
               f"{comando['azione']}|{comando['valore']}|{comando['target']}")
    return hmac.new(chiave.encode("utf-8"), stringa.encode("utf-8"),
                    hashlib.sha256).hexdigest()


def costruisci_comando(scelta):
    voce = COMANDI[scelta]
    comando = {
        "mittente": MITTENTE,
        "target": voce["target"],
        "azione": voce["azione"],
        "valore": voce["valore"],
        "timestamp": int(time.time()),
        "seq": int(time.time() * 1000),
    }
    comando["firma"] = firma_comando(comando, CHIAVE)
    return comando


def invia_comando(comando, host=PROXY_HOST, porta=PROXY_PORT):
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            # senza timeout la console resta bloccata se il proxy non risponde
            s.settimeout(12.0)  # piu' lungo dell'attesa del plant da parte del proxy
            s.connect((host, porta))
            messaggio = json.dumps(comando) + "\n"
            s.sendall(messaggio.encode("utf-8"))
            risposta = s.recv(4096).decode("utf-8")
            return risposta.strip()
    except ConnectionRefusedError:
        return "ERRORE: impossibile connettersi al proxy (è acceso?)"
    except socket.timeout:
        return "ERRORE: il proxy non ha risposto entro 12 secondi"
    except OSError as e:
        return f"ERRORE di rete: {e}"


def invia_stato_alla_dashboard(risposta):
    try:
        dati = json.loads(risposta)
    except json.JSONDecodeError:
        return  # risposta di blocco (testo semplice): niente da inviare
    if not isinstance(dati, dict) or "stato_nodi" not in dati:
        return

    richiesta = urllib.request.Request(
        f"{DASHBOARD_URL}/api/stato",
        data=json.dumps(dati).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        urllib.request.urlopen(richiesta, timeout=2)
    except OSError:
        pass  # dashboard spenta: la console funziona lo stesso


def main():
    if not CHIAVE:
        print("ERRORE: CHIAVE_CENTRALE non trovata nel file .env")
        return
    while True:
        mostra_menu()
        scelta = input("Scelta: ").strip()

        if scelta == "0":
            print("Uscita.")
            break
        if scelta not in COMANDI:
            print("Scelta non valida, riprova.")
            continue

        comando = costruisci_comando(scelta)
        print("JSON da inviare:", json.dumps(comando))
        risposta = invia_comando(comando)
        print("Risposta del proxy:", risposta)
        invia_stato_alla_dashboard(risposta)


if __name__ == "__main__":
    main()
