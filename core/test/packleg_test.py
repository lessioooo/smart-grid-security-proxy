import socket
import json
import time
import hmac
import hashlib
import os
from dotenv import load_dotenv

# Carica le variabili dal file .env (assicurati che .env sia nella stessa cartella o nella root)
load_dotenv()

PROXY_HOST = "127.0.0.1"
PROXY_PORT = 5000


def invia_comando_legittimo(mittente, nome_var_chiave, seq, azione, valore, target):
    chiave = os.getenv(nome_var_chiave)
    if not chiave:
        print(f"[!] ERRORE: Variabile '{nome_var_chiave}' non trovata nel file .env!")
        return

    timestamp = time.time()

    # Formato identico a quello verificato in security_engine.py
    stringa_da_firmare = f"{mittente}|{seq}|{timestamp}|{azione}|{valore}|{target}"
    firma = hmac.new(
        chiave.encode("utf-8"),
        stringa_da_firmare.encode("utf-8"),
        hashlib.sha256
    ).hexdigest()

    pacchetto = {
        "mittente": mittente,
        "seq": seq,
        "timestamp": timestamp,
        "azione": azione,
        "valore": valore,
        "target": target,
        "firma": firma
    }

    payload = (json.dumps(pacchetto) + "\n").encode("utf-8")

    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(5.0)
            s.connect((PROXY_HOST, PROXY_PORT))
            s.sendall(payload)
            risposta = s.recv(4096).decode("utf-8", errors="replace").strip()
            print(f"[->] Inviato: {azione}={valore} su '{target}' (seq={seq})")
            print(f"[<-] Risposta ricevuta: {risposta}\n")
    except Exception as e:
        print(f"[!] Errore di connessione al proxy: {e}\n")


if __name__ == "__main__":
    print("=== AVVIO TEST PACCHETTI LEGITTIMI (HMI SIMULATO) ===\n")

    # Uso int(time.time()) come seq iniziale così puoi rilanciare lo script
    # più volte senza dover riavviare proxy.py per colpa dell'anti-replay.
    seq_corrente = int(time.time())

    # Test 1: Impostazione frequenza valida (range 49.5 - 50.5)
    invia_comando_legittimo(
        mittente="centrale",
        nome_var_chiave="CHIAVE_CENTRALE",
        seq=seq_corrente,
        azione="SET_FREQUENCY",
        valore=50.0,
        target="cabina_residenziale"
    )

    # Pausa di 2 secondi per non far scattare il tuo Rate Limiting
    time.sleep(2)

    # Test 2: Impostazione tensione valida (range 18000 - 22000)
    invia_comando_legittimo(
        mittente="centrale",
        nome_var_chiave="CHIAVE_CENTRALE",
        seq=seq_corrente + 1,
        azione="SET_VOLTAGE",
        valore=20000,
        target="cabina_residenziale"
    )