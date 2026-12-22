import networkx as nx 
import json
import socket
import threading
import os
import math
import time
import logging

CHIUSO = "CHIUSO"
APERTO = "APERTO"
TRIP_BREAKER = "TRIP_BREAKER"
READ_STATE = "READ_STATE"  # Interrogazione di sola lettura da parte del proxy (stato di rete)
AZIONI = {TRIP_BREAKER, "SET_FREQUENCY", "SET_VOLTAGE", "SET_ACTIVE_POWER"}
LIMITI_PARAMETRI = {
    "SET_FREQUENCY": (49.5, 50.5),
    "SET_VOLTAGE": (18000, 22000),
    "SET_ACTIVE_POWER": (0, 500),
}
VALORI_BREAKER = {"0": CHIUSO, "1": APERTO}

# Indirizzo su cui il twin si mette in ascolto. Default locale (blindato).
# In Docker si imposta PLANT_BIND_HOST=0.0.0.0 nel docker-compose.yml
HOST = os.environ.get("PLANT_BIND_HOST", "127.0.0.1")
PORTA = 5001

#Legge dalla variabile d'ambiente IP_CONSENTITI l'elenco degli IP ammessi, se la variabile non esiste, ammette solo la macchina locale ("127.0.0.1").
IP_CONSENTITI = {ip.strip() for ip in os.environ.get("IP_CONSENTITI", "127.0.0.1").split(",")} 

def errore(codice): #Restituisce la generica risposta di errore
    return {"status": "ERROR", "codice_errore": codice}

# ATTENZIONE: la topologia di rete seguente è duplicata in core/topologia.py (il proxy ne ha
# bisogno per simulare il blocco N-1). Ogni modifica a nodi o archi va fatta in ENTRAMBI i file.

class SmartGridTwin:
    def __init__(self):
        self.grid = nx.DiGraph()
        self.lock = threading.Lock()  # Lock per garantire thread safety durante l'accesso alla rete
        nodi = [ #Definizione dei nodi con attributi di tipo e stato
            ("centrale", {"tipo": "sorgente", "stato": CHIUSO}),
            ("sottostazione_nord", {"tipo": "transito", "stato": CHIUSO}),
            ("sottostazione_sud", {"tipo": "transito", "stato": CHIUSO}),
            ("cabina_residenziale", {"tipo": "carico", "stato": CHIUSO}),
            ("cabina_scolastica", {"tipo": "carico", "stato": CHIUSO}),
            ("cabina_commerciale", {"tipo": "carico", "stato": CHIUSO}),
            ("cabina_sportiva", {"tipo": "carico", "stato": CHIUSO}),
            ("ospedale", {"tipo": "critico", "stato": CHIUSO})
        ]

        archi = [ #Definizione dei collegamenti direzionati del grafo
            ("centrale", "sottostazione_nord"),
            ("centrale", "sottostazione_sud"),
            ("sottostazione_nord", "cabina_residenziale"),
            ("sottostazione_nord", "cabina_scolastica"),
            ("sottostazione_nord", "ospedale"),
            ("sottostazione_sud", "cabina_commerciale"),
            ("sottostazione_sud", "cabina_sportiva"),
            ("sottostazione_sud", "ospedale")
        ]

        self.grid.add_nodes_from(nodi)
        self.grid.add_edges_from(archi)

    def stato_nodi(self):
        return {nome: attributi["stato"] for nome, attributi in self.grid.nodes(data=True)}

    def nodo_alimentato(self, nome): #Verifica se esiste un percorso di nodi chiusi dalla centrale al nodo indicato
        nodi_chiusi = [n for n, attributi in self.grid.nodes(data=True) if attributi["stato"] == CHIUSO]
        sottografo = self.grid.subgraph(nodi_chiusi) #Sottografo con i soli nodi chiusi
        try:
            return nx.has_path(sottografo, "centrale", nome)
        except nx.NodeNotFound: #La centrale o il nodo sono aperti, quindi non compaiono nel sottografo
            return False

    def ospedale_alimentato(self):
        return self.nodo_alimentato("ospedale")

    def parametri_nodi(self): #Restituisce i valori SET_* salvati, solo per i nodi alimentati
        parametri = {}
        for nome, attributi in self.grid.nodes(data=True):
            if not self.nodo_alimentato(nome): #Un nodo spento non mostra valori vecchi
                continue
            valori = {chiave: v for chiave, v in attributi.items() if chiave in LIMITI_PARAMETRI}
            if valori:
                parametri[nome] = valori
        return parametri

    def normalizza_proxy(self, cmd): #Il twin riceve ciò che arriva dal proxy e lo normalizza secondo i suoi parametri
        
        target = cmd.get("target")
        azione = cmd.get("azione")
        valore = cmd.get("valore")

        if isinstance(target, str): 
            target = target.strip().lower() #MAIUSCOLO -> minuscolo, rimuove spazi

        #Trasforma valore in stringa (esclude bool, considerato integer)
        if not isinstance(valore, bool):
            if isinstance(valore, float) and valore.is_integer(): #Float a parte decimale 0 -> int
                valore = int(valore)
            if isinstance(valore, (int, float)): #Qualsiasi int -> stringa
                valore = str(valore)

        # Restituisco i tre campi insieme (una tupla)
        return target, azione, valore

    def telemetria(self): #Generalizza il dizionario di risposta, chiamato all'occorrenza (esegui_comando e proxy)
        return {
            "status": "SUCCESS",
            "ospedale_alimentato": self.ospedale_alimentato(),
            "stato_nodi": self.stato_nodi(),
            "parametri": self.parametri_nodi(),
        }

    def esegui_comando(self, cmd):
        target, azione, valore = self.normalizza_proxy(cmd)

        # Sola lettura: restituisce lo stato senza modificare nulla
        if azione == READ_STATE:
            with self.lock:
                return self.telemetria()

        # Scadenza facoltativa: se presente ed è un bool o non numerico, restituisce errore
        scade = cmd.get("scade") # scade è un numero in secondi dopo cui il comando diventa vecchio
        if scade is not None and (isinstance(scade, bool) or not isinstance(scade, (int, float))):
            return errore("CAMPO_NON_VALIDO")

        # Controllo i tre campi: assente -> CAMPO_MANCANTE, presente ma non stringa -> CAMPO_NON_VALIDO
        for contenuto in (target, azione, valore):
            if contenuto is None:
                return errore("CAMPO_MANCANTE")
            if not isinstance(contenuto, str):
                return errore("CAMPO_NON_VALIDO")
        if azione not in AZIONI:
            return errore("AZIONE_SCONOSCIUTA")
        if azione == TRIP_BREAKER:
            # Interruttore: il valore deve essere "0" o "1"
            if valore not in VALORI_BREAKER:
                return errore("VALORE_NON_VALIDO")
        else:
            # Azione numerica: il valore arriva come stringa, lo converto in numero
            try:
                numero = float(valore)
            except ValueError:
                return errore("VALORE_NON_VALIDO")
            # float() accetta anche "nan" e "inf": li escludo
            if not math.isfinite(numero):
                return errore("VALORE_NON_VALIDO")
            # Controllo che il numero sia dentro i limiti dell'azione
            minimo, massimo = LIMITI_PARAMETRI[azione]
            if not (minimo <= numero <= massimo):
                return errore("VALORE_FUORI_RANGE")
        if target not in self.grid.nodes:
            return errore("NODO_INESISTENTE")

        # Il lock garantisce che un solo thread alla volta modifichi lo stato
        with self.lock:
            if scade is not None and time.time() > scade:
                return errore("COMANDO_SCADUTO")
            if azione == TRIP_BREAKER:
                # Apro o chiudo l'interruttore: è sempre permesso
                self.grid.nodes[target]["stato"] = VALORI_BREAKER[valore]
            else:
                # Un nodo senza corrente non accetta parametri elettrici
                if not self.nodo_alimentato(target):
                    return errore("NODO_SCOLLEGATO")
                # Salvo il numero come attributo del nodo (es. "SET_VOLTAGE": 20000.0)
                self.grid.nodes[target][azione] = numero
            return self.telemetria()
    
    def processa_json(self, testo):
        try:
            cmd = json.loads(testo) #Decodifica la stringa json in un dizionario python
        except (ValueError, TypeError, RecursionError): #ValueError comprende JSON rotto e numeri enormi
            return errore("JSON_NON_VALIDO")
        if not isinstance(cmd, dict):
            return errore("JSON_NON_VALIDO")
        return self.esegui_comando(cmd)  

def messaggio_completo(dati): #Il messaggio e' finito se contiene un a capo o se e' gia' un JSON intero
    if b"\n" in dati:
        return True
    try:
        json.loads(dati)
        return True
    except (ValueError, RecursionError):
        return False

def stampa_pacchetto(addr, dati): #Stampa il JSON ricevuto, appena arriva e prima di elaborarlo
    testo = dati.decode("utf-8", errors="replace") #byte -> testo
    testo = testo.replace("\r", " ").replace("\n", " ")[:500]  #Sostituisce l'a capo con uno spazio: sta tutto su UNA RIGA SOLA, evitando l'alterazione del log. Limita a 500 caratteri: il log non si riempie di testo inutile
    logging.info("[RX] da=%s byte=%d json=%s", addr[0], len(dati), testo) #RECEIVED: Dice da quale IP arriva, quanti byte e il JSON ricevuto 


def gestisci_client(conn, addr, twin):
    with conn:
        conn.settimeout(5.0)  #Se per 5 secondi non arriva niente solleva eccezione
        dati = b""
        timeout_scaduto = False  # Diventa True solo se il tempo scade davvero
        try:
            # TCP puo' spezzare il messaggio: leggo a pezzi finche' non e' completo (circa 4096 byte al massimo)
            while len(dati) < 4096:  # si ferma esattamente a 4096 byte
                pezzo = conn.recv(min(1024, 4096 - len(dati)))  # non legge mai oltre il tetto
                if not pezzo:  # il client ha chiuso la connessione
                    break
                dati += pezzo
                if messaggio_completo(dati):
                    break
        except socket.timeout:
            timeout_scaduto = True  # elaboro comunque quello che e' arrivato 
        except OSError: #Errore di connessione
            logging.warning("Errore di connessione con %s", addr[0])
            return
        
        stampa_pacchetto(addr, dati) #Mostro il JSON arrivato, anche se poi risulta invalido
        testo = dati.decode("utf-8", errors="replace") #Byte -> stringa
        if testo:
            risposta = twin.processa_json(testo)
        elif timeout_scaduto:
            risposta = errore("TIMEOUT")
        else:
            risposta = errore("MESSAGGIO_VUOTO")

        logging.info("[TX] a=%s esito=%s", addr[0], risposta.get("codice_errore", risposta["status"])) #TRANSMITTED: Registro l'esito della risposta (codice_errore o SUCCESS) e l'IP del client
        try:
            conn.sendall((json.dumps(risposta) + "\n").encode("utf-8")) #Dizionario -> testo JSON -> byte
        except OSError:
            pass  # Il client ha gia' chiuso

def avvia_server():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    twin = SmartGridTwin()
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM) #Socket IPv4 (AF_INET) su protocollo TCP (SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1) #Permette di riavviare subito il server
    server.bind((HOST, PORTA)) #Assegna al socket host e porta (5001)
    server.listen() #Il server si mette in ascolto
    logging.info("Sportello aperto sulla porta %s", PORTA)
    while True: #Server continua all'infinito
        conn, addr = server.accept() #Aspetta una connessione: restituisce il socket e l'indirizzo del client
        if addr[0] not in IP_CONSENTITI: #IP non autorizzato: chiude la connessione
            logging.warning("Connessione rifiutata da %s", addr[0])
            conn.close()
            continue
        logging.info("[CONNESSIONE] da=%s", addr[0]) #Connessione accettata: il JSON arriva subito dopo
        thread = threading.Thread( #Un thread per ogni client, per gestirne più di uno insieme
            target = gestisci_client,
            args = (conn, addr, twin),
            daemon = True  # Si chiude quando termina il programma principale
        )
        thread.start()

if __name__ == "__main__":
    avvia_server()