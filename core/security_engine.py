import threading
import time
import requests
import hmac
import hashlib
import os
import math
import ipaddress
from dotenv import load_dotenv 

load_dotenv()


IP_BANNATI = set()      # indirizzi singoli
RETI_BANNATE = []       # intervalli CIDR, es. 1.10.16.0/20
# Firme sempre attive, anche quando il download delle liste riesce
FIRME_BASE = ("DROP TABLE", "SELECT", "UNION", "1=1", "; RM -RF", "/ETC/PASSWD")
FIRME_MALEVOLE = list(FIRME_BASE)
ULTIMI_SEQ_VISTI = {} 
LOCK_IP = threading.Lock()
LOCK_SEQ = threading.Lock()

REGOLE_ELETTRICHE = {
    "SET_FREQUENCY": (49.5, 50.5),
    "SET_VOLTAGE": (18000, 22000),
    "SET_ACTIVE_POWER": (0, 500),
    "TRIP_BREAKER": (0, 1)
}

# Dizionario delle zone intoccabili basato sulla topologia a 8 Nodi
REGOLE_TOPOLOGICHE = {
    "ospedale": ["SHUTDOWN", "OFF", "DISCONNECT"],
    "centrale": ["SHUTDOWN", "OFF", "HALT"],
    "sottostazione_nord": ["SHUTDOWN", "OFF"],
    "sottostazione_sud": ["SHUTDOWN", "OFF"]
    # Le cabine residenziali, scolastiche, commerciali e sportive 
    # non sono qui perché possono subire distacchi legittimi.
}

MAPPA_CHIAVI = {
    "ospedale": "CHIAVE_OSPEDALE_NORD",
    "centrale": "CHIAVE_CENTRALE",
    "sottostazione_nord": "CHIAVE_SOTTOSTAZIONE_NORD",
    "sottostazione_sud": "CHIAVE_SOTTOSTAZIONE_SUD",
    "cabina_residenziale": "CHIAVE_CABINA_RESIDENZIALE",
    "cabina_scolastica": "CHIAVE_CABINA_SCOLASTICA",
    "cabina_commerciale": "CHIAVE_CABINA_COMMERCIALE",
    "cabina_sportiva": "CHIAVE_CABINA_SPORTIVA"
}

"""
la seguente funzione implementa l'autenticazione dei pacchetti SCADA tramite firme HMAC.
come funziona:
1. il mittente firma il pacchetto con una pre-shared key univoca caricata dal file .env.
2. il pacchetto deve contenere un 'timestamp'. se il pacchetto ha più di 5 secondi di ritardo, viene scartato (difesa base contro replay attack ritardati).
3. ogni nodo deve incrementare un contatore 'seq' ad ogni invio. Il NIDS memorizza l'ultimo 'seq' valido. Se riceve un 'seq' minore o uguale, significa che un attaccante sta reinviando un pacchetto valido 
   catturato in precedenza. Il pacchetto viene droppato.
"""
def is_pacchetto_autentico(json_data):
    """
    Autentica il pacchetto SCADA tramite HMAC-SHA256, finestra temporale (±5s)
    e sequence number strettamente crescente per mittente (anti-replay).
    """
    mittente = json_data.get("mittente")
    seq = json_data.get("seq")
    timestamp = json_data.get("timestamp")
    azione = json_data.get("azione")
    target = json_data.get("target")
    firma_ricevuta = json_data.get("firma")
    valore = str(json_data.get("valore", "0"))

    if not isinstance(mittente, str) or not mittente:
        return False, "Pacchetto malformato: mittente assente o non valido"
    if mittente not in MAPPA_CHIAVI:
        return False, "Pacchetto malformato: mittente non riconosciuto"

    nome_variabile_chiave = MAPPA_CHIAVI[mittente]
    chiave_stringa = os.getenv(nome_variabile_chiave)
    if not chiave_stringa:
        return False, f"Errore Server: Chiave segreta per {mittente} non trovata nelle variabili d'ambiente"

    chiave_bytes = chiave_stringa.encode("utf-8")

    if seq is None or timestamp is None:
        return False, "Pacchetto malformato: seq o timestamp assente"

    if isinstance(seq, bool) or isinstance(timestamp, bool):
        return False, "Pacchetto malformato: seq o timestamp non numerici"

    if isinstance(seq, float):
        return False, "Pacchetto malformato: seq deve essere intero"

    try:
        timestamp_float = float(timestamp)
        seq_int = int(seq)
    except (ValueError, TypeError):
        return False, "Pacchetto malformato: seq o timestamp non numerici"

    if not math.isfinite(timestamp_float) or abs(time.time() - timestamp_float) > 5.0:
        return False, "Pacchetto droppato: timestamp fuori dal range consentito (Replay Attack o orologi desincronizzati)"

    if not isinstance(firma_ricevuta, str) or not firma_ricevuta:
        return False, "Pacchetto malformato: firma HMAC assente o non valida"

    stringa_da_verificare = f"{mittente}|{seq}|{timestamp}|{azione}|{valore}|{target}"
    hash_calcolato = hmac.new(
        chiave_bytes, stringa_da_verificare.encode("utf-8"), hashlib.sha256
    ).hexdigest()

    if not hmac.compare_digest(hash_calcolato, firma_ricevuta):
        return False, "Pacchetto droppato: firma non valida (Spoofing o Man-in-the-Middle)"

    with LOCK_SEQ:
        ultimo_seq = ULTIMI_SEQ_VISTI.get(mittente, 0)
        if seq_int <= ultimo_seq:
            return False, (
                f"Pacchetto droppato: sequence number non valido. "
                f"Ricevuto {seq_int}, ultimo valido {ultimo_seq} (Replay Attack)"
            )
        ULTIMI_SEQ_VISTI[mittente] = seq_int

    return True, "Pacchetto autentico"

# Potenza minima (MW) impostabile sui nodi critici (ospedale e centrale)
MIN_POTENZA_CRITICA = 10.0
NODI_POTENZA_CRITICA = {"ospedale", "centrale"}

def is_potenza_critica_vietata(azione, target, valore):
    """Impedisce di abbassare sotto soglia la potenza di nodi critici (ospedale, centrale)."""
    return (
        str(target).strip().lower() in NODI_POTENZA_CRITICA
        and str(azione).strip().upper() == "SET_ACTIVE_POWER"
        and valore < MIN_POTENZA_CRITICA
    )

def is_azione_bannata(azione, target):
    # Trasformo in minuscolo per evitare case-sensitivity (es. Ospedale vs ospedale)
    target_pulito = str(target).lower().strip()
    azione_pulita = str(azione).upper().strip()

    if target_pulito in REGOLE_TOPOLOGICHE:
        # Se l'azione richiesta è nella lista nera di quel target, blocca tutto
        if azione_pulita in REGOLE_TOPOLOGICHE[target_pulito]:
            return True
            
    return False

def analizza_blacklist(testo):
    """Separa gli indirizzi singoli dagli intervalli CIDR. Le righe non valide vengono ignorate."""
    singoli, reti = set(), []
    for riga in testo.splitlines():
        riga = riga.split("#")[0].strip()
        if not riga:
            continue
        try:
            rete = ipaddress.ip_network(riga, strict=False)
        except ValueError:
            continue
        if rete.num_addresses == 1:
            singoli.add(str(rete.network_address))
        else:
            reti.append(rete)
    return singoli, reti

def refresh_banned_ips():
    """Aggiorna la lista di IP bannati da Emerging Threats ogni 24 ore."""
    while True:
        try:
            url = "https://rules.emergingthreats.net/fwrules/emerging-Block-IPs.txt"
            response = requests.get(url, timeout=10)

            # Verifica esplicita dello status code HTTP 200 prima di aggiornare il set
            if response.status_code == 200:
                singoli, reti = analizza_blacklist(response.text)
                if singoli or reti:  # una risposta vuota non deve cancellare la lista valida
                    with LOCK_IP:
                        IP_BANNATI.clear()
                        IP_BANNATI.update(singoli)
                        RETI_BANNATE[:] = reti
                    print(f"[*] Lista IP bannati aggiornata: {len(singoli)} indirizzi, {len(reti)} intervalli")
                else:
                    print("[!] Feed IP bannati vuoto o non valido: mantenuta la lista precedente.")
            else:
                print(f"[!] Errore HTTP {response.status_code} durante l'aggiornamento della lista IP bannati.")
        except Exception as e:
            print(f"[!] Errore durante l'aggiornamento della lista IP bannati: {e}")

        time.sleep(86400)
    
def is_ip_banned(ip): # controlla se l'IP è bannato
    try:
        indirizzo = ipaddress.ip_address(ip)
    except ValueError:
        return True  # un indirizzo illeggibile non va fatto passare
    with LOCK_IP:
        return ip in IP_BANNATI or any(indirizzo in rete for rete in RETI_BANNATE)

def load_dinamic_signatures():
    """Carica le firme malevole da fonti esterne (SecLists) e le normalizza in maiuscolo."""
    print("[*] Caricamento firme malevole dinamiche...")
    url_minacce = [
        "https://raw.githubusercontent.com/danielmiessler/SecLists/master/Fuzzing/Databases/SQLi/quick-SQLi.txt",
        "https://raw.githubusercontent.com/danielmiessler/SecLists/master/Fuzzing/command-injection-commix.txt",
        "https://raw.githubusercontent.com/danielmiessler/SecLists/master/Fuzzing/LFI/LFI-Jhaddix.txt",
    ]
    firme_set = set()

    for url in url_minacce:
        nome_file = url.split("/")[-1]
        print(f"[*] Caricamento firme malevole da {nome_file}...")

        try:
            response = requests.get(url, timeout=10)
            if response.status_code == 200:
                for riga in response.text.splitlines():
                    firma = riga.strip()
                    if len(firma) >= 3 and not firma.startswith("#"):
                        firme_set.add(firma.upper())
            else:
                print(f"[!] Errore HTTP {response.status_code} per {nome_file} (file ignorato)")
        except Exception as e:
            print(f"[!] Errore durante il caricamento delle firme da {nome_file}: {e}")

    if not firme_set:
        print("[!] Nessuna firma scaricata: restano attive solo quelle di base.")
    FIRME_MALEVOLE[:] = sorted(firme_set.union(FIRME_BASE))
    print(f"[*] Caricamento firme malevole completato. Totale firme caricate: {len(FIRME_MALEVOLE)}")
        
def is_payload_malicious(valore): # controlla se il payload contiene firme malevole
    valore_str = str(valore).upper()
    return any(firma in valore_str for firma in FIRME_MALEVOLE)

def valida_regola_fisica(azione, valore):
    """
    Controlla se il valore è valido per l'azione specificata:
    - TRIP_BREAKER accetta solo valori discreti 0 o 1.
    - Le grandezze elettriche continue vengono verificate nei rispettivi intervalli.
    """
    if isinstance(valore, bool):
        return False

    try:
        valore_numerico = float(valore)
    except (ValueError, TypeError):
        return False

    if not math.isfinite(valore_numerico):
        return False

    if azione == "TRIP_BREAKER":
        return valore_numerico in (0.0, 1.0)

    limiti_consentiti = REGOLE_ELETTRICHE.get(azione)
    if limiti_consentiti is None:
        return False

    minimo, massimo = limiti_consentiti
    return minimo <= valore_numerico <= massimo