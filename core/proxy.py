import os
import socket
import threading
import json
import time
import math
import requests
from security_engine import (
    is_ip_banned,
    is_payload_malicious,
    valida_regola_fisica,
    load_dinamic_signatures,
    refresh_banned_ips,
    is_azione_bannata,
    is_pacchetto_autentico,
)
from topologia import (
    NODI,
    CHIUSO,
    APERTO,
    ospedale_alimentato,
)
from logger import log_allarme

# configurazione rete: usa le variabili d'ambiente in Docker, altrimenti fallback locale
HOST = os.getenv("PROXY_HOST", "127.0.0.1")
PORT = int(os.getenv("PROXY_PORT", 5000))
PLANT_HOST = os.getenv("PLANT_HOST", "127.0.0.1")
PLANT_PORT = int(os.getenv("PLANT_PORT", 5001))
DASHBOARD_URL = os.getenv("DASHBOARD_URL", "").strip()

RATE_LIMIT = 1.0
MAX_PACKET_BYTES = 4096  # dimensione massima del pacchetto JSON in byte
CLIENT_TIMEOUT = 2.0  # timeout per la connessione verso il plant in secondi
LOCK_IP_TRACKER = threading.Lock()
IP_TRACKER = {}

# copia locale dello stato degli interruttori, aggiornata dalle risposte del plant
STATO_NODI = {n: CHIUSO for n in NODI}
LOCK_TOPOLOGIA = threading.Lock()  # protegge "controllo + inoltro + aggiornamento"


def notifica_dashboard(risp, tentativi=1):
    # invia lo stato aggiornato alla dashboard in background senza bloccare il proxy
    if not DASHBOARD_URL or not isinstance(risp, dict) or "stato_nodi" not in risp:
        return

    def _invia():
        for i in range(tentativi):
            try:
                r = requests.post(DASHBOARD_URL, json=risp, timeout=1.0)
                if r.status_code == 200:
                    return
            except requests.RequestException:
                pass
            if i + 1 < tentativi:
                time.sleep(1.0)

    threading.Thread(target=_invia, daemon=True).start()


def inoltra_al_plant(dati_ridotti):
    # apre la connessione verso il plant, invia il comando e restituisce i byte di risposta.
    dati_per_plant = (json.dumps(dati_ridotti) + "\n").encode('utf-8')
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(5.0)
        s.connect((PLANT_HOST, PLANT_PORT))
        s.sendall(dati_per_plant)
        risposta = b""
        while len(risposta) < MAX_PACKET_BYTES:
            chunk = s.recv(min(1024, MAX_PACKET_BYTES - len(risposta)))
            if not chunk:
                break
            risposta += chunk
            if b"\n" in chunk:
                break
    return risposta


def aggiorna_stato_da_risposta(risposta):
    # allinea la copia locale allo stato reale comunicato dal plant. Va chiamata sotto LOCK_TOPOLOGIA.
    try:
        risp = json.loads(risposta.decode('utf-8'))
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(risp, dict) or risp.get("status") != "SUCCESS":
        return risp if isinstance(risp, dict) else None
    stato = risp.get("stato_nodi")
    if isinstance(stato, dict) and set(stato) == set(NODI):
        STATO_NODI.clear()
        STATO_NODI.update(stato)
    return risp


def isolerebbe_ospedale(target, valore):
    # simula l'apertura (valore 1) e dice se l'ospedale resterebbe senza percorso. Chiusure sempre ammesse.
    if valore != 1.0 or target not in STATO_NODI:
        return False
    simulato = dict(STATO_NODI)
    simulato[target] = APERTO
    return not ospedale_alimentato(simulato)


def sincronizza_stato():
    # all'avvio legge lo stato reale del plant. Usa una chiusura della centrale (nessun effetto se già chiusa).
    try:
        with LOCK_TOPOLOGIA:
            risposta = inoltra_al_plant({"target": "centrale", "azione": "TRIP_BREAKER", "valore": 0})
            risp = aggiorna_stato_da_risposta(risposta)
        print("[*] Stato degli interruttori sincronizzato con il plant.")
        notifica_dashboard(risp, tentativi=5)
    except Exception as e:
        print(f"[!] Sincronizzazione stato fallita ({e}): si assume tutto CHIUSO.")


def messaggio_completo(dati):
    if b'\n' in dati:
        return True
    try:
        json.loads(dati)
        return True
    except (ValueError, RecursionError):
        return False


def ricevi_messaggio(client_socket):
    client_socket.settimeout(CLIENT_TIMEOUT)
    dati = b""
    try:
        while len(dati) < MAX_PACKET_BYTES:
            # chiede al massimo i byte mancanti per non sforare mai 4096
            chunk = client_socket.recv(min(1024, MAX_PACKET_BYTES - len(dati)))
            if not chunk:  # il client ha chiuso la connessione
                break
            dati += chunk
            if messaggio_completo(dati):
                return dati, False
    except socket.timeout:
        return dati, False

    # se esce dal while avendo riempito il buffer senza finire il messaggio, è troppo grande
    troppo_grande = len(dati) >= MAX_PACKET_BYTES and not messaggio_completo(dati)
    return dati, troppo_grande


def connection_handler(client_socket, address):
    ip_source = address[0]
    print(f"[*] Connessione stabilita con {ip_source}")

    try:
        dati_grezzi, troppo_grande = ricevi_messaggio(client_socket)

        if not dati_grezzi:
            return

        if troppo_grande:
            print(f"[!] Pacchetto troppo grande ricevuto da {ip_source}. Ignorato.")
            log_allarme(ip_source, "N/A", "N/A", "Pacchetto troppo grande (> 4096 byte)")
            client_socket.sendall("[!] ERRORE: PACCHETTO_TROPPO_GRANDE".encode("utf-8"))
            return

        tempo_attuale = time.time()
        with LOCK_IP_TRACKER:
            ultimo_accesso = IP_TRACKER.get(ip_source, 0)  # Prende l'ultimo accesso, o 0 se è la prima volta
            IP_TRACKER[ip_source] = tempo_attuale

        # Controllo se l'IP che cerca di connettersi supera il limite di connessioni per secondo
        if tempo_attuale - ultimo_accesso < RATE_LIMIT:
            print(f"[!] Connessione da {ip_source} rifiutata per rate limiting.")
            log_allarme(ip_source, "N/A", "N/A", "Rate limiting")
            client_socket.sendall("[!] Connessione rifiutata per rate limiting.".encode('utf-8'))
            return

        # Serie di stateful inspection per controllare se il pacchetto ricevuto è malevolo o meno
        if is_ip_banned(ip_source):
            print(f"[!] Connessione da IP bannato: {ip_source}. Connessione terminata.")
            log_allarme(ip_source, "N/A", "N/A", "IP bannato")
            client_socket.sendall(f"[!] Connessione da IP bannato: {ip_source}. Connessione terminata.".encode('utf-8'))
            return

        data = dati_grezzi.decode('utf-8')
        json_data = json.loads(data)

        # Type checking anti fuzzing: controllo che il pacchetto ricevuto sia un dizionario JSON valido
        if not isinstance(json_data, dict):
            print(f"[!] Pacchetto JSON non valido ricevuto da {ip_source}. Ignorato.")
            log_allarme(ip_source, "N/A", "N/A", "Pacchetto JSON non valido")
            client_socket.sendall("[!] ERRORE: PACCHETTO_JSON_NON_VALIDO".encode('utf-8'))
            return

        esito_hmac, messaggio_errore_hmac = is_pacchetto_autentico(json_data)
        if not esito_hmac:
            target_log = str(json_data.get("target", "N/A"))[:50]
            azione_log = str(json_data.get("azione", "N/A"))[:50]
            print(f"[!] Blocco Crittografico da {ip_source}: {messaggio_errore_hmac}")
            log_allarme(ip_source, target_log, azione_log, f"Fallimento HMAC: {messaggio_errore_hmac}")
            client_socket.sendall(f"[!] Connessione terminata: {messaggio_errore_hmac}".encode('utf-8'))
            return

        # Estraggo i campi dal JSON ricevuto e verifico che siano presenti e del tipo corretto
        mittente_raw = json_data.get("mittente")
        azione_raw = json_data.get("azione")
        target_raw = json_data.get("target")
        valore_raw = json_data.get("valore")

        if azione_raw is None or target_raw is None or valore_raw is None:
            print(f"[!] Campi obbligatori mancanti da {ip_source}. Ignorato.")
            log_allarme(ip_source, str(target_raw)[:50], str(azione_raw)[:50], "Campi obbligatori mancanti")
            client_socket.sendall("[!] ERRORE: CAMPO_MANCANTE".encode('utf-8'))
            return

        if not isinstance(mittente_raw, str) or not isinstance(target_raw, str) or not isinstance(azione_raw, str):
            print(f"[!] Tipo di campo non valido ricevuto da {ip_source}. Ignorato.")
            log_allarme(ip_source, str(target_raw)[:50], str(azione_raw)[:50], "Tipo campo non valido")
            client_socket.sendall("[!] ERRORE: TIPO_CAMPO_NON_VALIDO".encode('utf-8'))
            return

        mittente = mittente_raw.strip().upper()
        azione = azione_raw.strip().upper()
        target = target_raw.strip().upper()

        if len(mittente) > 50 or len(target) > 50 or len(azione) > 50:
            print(f"[!] Pacchetto con mittente, target o azione troppo lungo ricevuto da {ip_source}. Ignorato.")
            log_allarme(ip_source, target[:50], azione[:50], "Pacchetto con mittente, target o azione troppo lungo")
            client_socket.sendall("[!] ERRORE: MITTENTE_O_TARGET_TROPPO_LUNGO".encode('utf-8'))
            return

        # Controllo firme malevole prima del cast numerico, così intercetta SQLi/CMD/LFI
        if is_payload_malicious(valore_raw):
            print(f"[!] Payload malevolo rilevato da {ip_source}. Connessione terminata.")
            log_allarme(ip_source, target, azione, "Payload malevolo")
            client_socket.sendall(f"[!] Payload malevolo rilevato da {ip_source}. Connessione terminata.".encode('utf-8'))
            return

        if isinstance(valore_raw, bool):
            print(f"[!] Valore booleano ricevuto da {ip_source}. Ignorato.")
            log_allarme(ip_source, target, "Fuzzing Type", "Il parametro valore non può essere booleano")
            client_socket.sendall("[!] ERRORE: VALORE_NON_NUMERICO".encode('utf-8'))
            return

        try:
            valore = float(valore_raw)
        except (ValueError, TypeError):
            print(f"[!] Valore non numerico ricevuto da {ip_source}. Ignorato.")
            log_allarme(ip_source, target, "Fuzzing Type", "Il parametro valore non è un numero")
            client_socket.sendall("[!] ERRORE: VALORE_NON_NUMERICO".encode('utf-8'))
            return

        if not math.isfinite(valore):
            print(f"[!] Valore non finito (nan/inf) ricevuto da {ip_source}. Ignorato.")
            log_allarme(ip_source, target, "Fuzzing Type", "Il parametro valore non è finito")
            client_socket.sendall("[!] ERRORE: VALORE_NON_NUMERICO".encode('utf-8'))
            return

        # Blacklist topologica prima dei limiti fisici per classificare correttamente azioni vietate (es. SHUTDOWN, OFF)
        if is_azione_bannata(azione, target):
            print(f"[!] Tentativo di azione bannata (Azione: {azione}, Target: {target}).")
            log_allarme(ip_source, target, azione, "Azione bannata")
            client_socket.sendall(f"[!] Tentativo di azione bannata (Azione: {azione}, Target: {target}).".encode('utf-8'))
            return

        if not valida_regola_fisica(azione, valore):
            print(f"[!] BLOCCO ANOMALIA: Violazione limiti fisici (Azione: {azione}, Valore: {valore}).")
            log_allarme(ip_source, target, azione, "Violazione limiti fisici")
            client_socket.sendall(f"[!] BLOCCO ANOMALIA: Violazione limiti fisici (Azione: {azione}, Valore: {valore}).".encode('utf-8'))
            return

        dati_ridotti = {
            "target": target,
            "azione": azione,
            "valore": valore,
        }
        target_nodo = target.lower()

        if azione == "TRIP_BREAKER":
            # nessun altro trip può inserirsi tra simulazione e inoltro
            with LOCK_TOPOLOGIA:
                if isolerebbe_ospedale(target_nodo, valore):
                    print(f"[!] BLOCCO N-1: il comando su {target} isolerebbe l'ospedale.")
                    log_allarme(ip_source, target, azione, "Isolamento ospedale negato (violazione N-1)")
                    client_socket.sendall(
                        f"[!] BLOCCO SAFETY: il comando su {target} isolerebbe l'ospedale.".encode('utf-8')
                    )
                    return
                print(f"[+] Pacchetto da {mittente} sicuro. Aperta connessione verso il plant.")
                risposta_simulatore = inoltra_al_plant(dati_ridotti)
                risp = aggiorna_stato_da_risposta(risposta_simulatore)
            # se nonostante tutto l'ospedale è spento, allarme critico
            if risp and risp.get("status") == "SUCCESS" and risp.get("ospedale_alimentato") is False:
                log_allarme(ip_source, target, azione, "CRITICO: ospedale non alimentato dopo il comando")
            notifica_dashboard(risp)
        else:
            print(f"[+] Pacchetto da {mittente} sicuro. Aperta connessione verso il plant.")
            risposta_simulatore = inoltra_al_plant(dati_ridotti)
            try:
                risp = json.loads(risposta_simulatore.decode('utf-8'))
                if isinstance(risp, dict) and risp.get("status") == "SUCCESS":
                    notifica_dashboard(risp)
            except (ValueError, UnicodeDecodeError):
                pass

        # Rimando la risposta indietro al mittente che ha iniziato la comunicazione
        client_socket.sendall(risposta_simulatore)
        print(f"[+] Risposta del plant recapitata a {mittente}.")

    except UnicodeDecodeError:
        print(f"[!] Byte non UTF-8 ricevuti da {ip_source}. Ignorato.")
        log_allarme(ip_source, "N/A", "N/A", "Encoding UTF-8 non valido")
        try:
            client_socket.sendall("[!] ERRORE: ENCODING_NON_VALIDO".encode('utf-8'))
        except OSError:
            pass

    except json.JSONDecodeError:
        print(f"[!] Pacchetto non JSON ricevuto da {ip_source}. Ignorato.")
        log_allarme(ip_source, "N/A", "N/A", "Pacchetto non JSON")
        try:
            client_socket.sendall("[!] ERRORE: PACCHETTO_NON_JSON".encode('utf-8'))
        except OSError:
            pass

    except Exception as e:
        print(f"[!] Errore durante la gestione della connessione da {ip_source}: {e}")
        log_allarme(ip_source, "N/A", "N/A", f"Errore interno: {e}")

    finally:
        client_socket.close()
    print(f"[*] Connessione con {ip_source} chiusa.")


def start_nids():
    server_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)  # Socket TCP IPv4
    server_socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)

    try:
        server_socket.bind((HOST, PORT))
        server_socket.listen(5)
        print(f"[*] NIDS listening on {HOST}:{PORT}")

        while True:
            client_socket, address = server_socket.accept()
            print(f"[*] Connessione ricevuta da {address}")
            thread = threading.Thread(target=connection_handler, args=(client_socket, address), daemon=True)
            thread.start()
            print(f"[*] Connessioni attive: {threading.active_count() - 1}")

    except KeyboardInterrupt:
        print("\n[!] Chiusura del NIDS...")
    finally:
        server_socket.close()


if __name__ == "__main__":
    load_dinamic_signatures()  # Carica le firme malevole dinamiche all'avvio
    thread_ip = threading.Thread(target=refresh_banned_ips, daemon=True)  # Thread per aggiornare gli IP bannati
    thread_ip.start()
    sincronizza_stato()  # Allinea lo stato locale degli interruttori con il plant

    start_nids()