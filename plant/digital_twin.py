import networkx as nx 
import json
import socket
import threading
import os
import math
import logging

CHIUSO = "CHIUSO"
APERTO = "APERTO"

TRIP_BREAKER = "TRIP_BREAKER"
AZIONI = {TRIP_BREAKER, "SET_FREQUENCY", "SET_VOLTAGE", "SET_ACTIVE_POWER"}
LIMITI_PARAMETRI = {
    "SET_FREQUENCY": (49.5, 50.5),
    "SET_VOLTAGE": (18000, 22000),
    "SET_ACTIVE_POWER": (0, 500),
}
VALORI_BREAKER = {"0": CHIUSO, "1": APERTO}

HOST = "0.0.0.0"
PORTA = 5001

#Legge dalla variabile d'ambiente IP_CONSENTITI l'elenco degli IP ammessi, se la variabile non esiste, ammette solo la macchina locale ("127.0.0.1").
IP_CONSENTITI = {ip.strip() for ip in os.environ.get("IP_CONSENTITI", "127.0.0.1").split(",")} 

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

    def parametri_nodi(self): #Restituisce i valori SET_* salvati, solo per i nodi che ne hanno
        parametri = {}
        for nome, attributi in self.grid.nodes(data=True):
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

    def esegui_comando(self, cmd):
        target, azione, valore = self.normalizza_proxy(cmd)

        if not isinstance(target, str) or not isinstance(azione, str) or not isinstance(valore, str):
            return {"status": "ERROR", "codice_errore": "CAMPO_MANCANTE"}
        if azione not in AZIONI:
            return {"status": "ERROR", "codice_errore": "AZIONE_SCONOSCIUTA"}
        if azione == TRIP_BREAKER:
            # Interruttore: il valore deve essere "0" o "1"
            if valore not in VALORI_BREAKER:
                return {"status": "ERROR", "codice_errore": "VALORE_NON_VALIDO"}
        else:
            # Azione numerica: il valore arriva come stringa, lo converto in numero
            try:
                numero = float(valore)
            except ValueError:
                return {"status": "ERROR", "codice_errore": "VALORE_NON_VALIDO"}
            # float() accetta anche "nan" e "inf": li escludo
            if not math.isfinite(numero):
                return {"status": "ERROR", "codice_errore": "VALORE_NON_VALIDO"}
            # Controllo che il numero sia dentro i limiti dell'azione
            minimo, massimo = LIMITI_PARAMETRI[azione]
            if not (minimo <= numero <= massimo):
                return {"status": "ERROR", "codice_errore": "VALORE_FUORI_RANGE"}
        if target not in self.grid.nodes:
            return {"status": "ERROR", "codice_errore": "NODO_INESISTENTE"}

        # Il lock garantisce che un solo thread alla volta modifichi lo stato
        with self.lock:
            if azione == TRIP_BREAKER:
                # Apro o chiudo l'interruttore: è sempre permesso
                self.grid.nodes[target]["stato"] = VALORI_BREAKER[valore]
            else:
                # Un nodo senza corrente non accetta parametri elettrici
                if not self.nodo_alimentato(target):
                    return {"status": "ERROR", "codice_errore": "NODO_SCOLLEGATO"}
                # Salvo il numero come attributo del nodo (es. "SET_VOLTAGE": 20000.0)
                self.grid.nodes[target][azione] = numero
            return {
                "status": "SUCCESS",
                "ospedale_alimentato": self.ospedale_alimentato(),
                "stato_nodi": self.stato_nodi(),
                "parametri": self.parametri_nodi(),
            }
    
    def processa_json(self, testo):
        try:
            cmd = json.loads(testo) #Decodifica la stringa json in un dizionario python
        except (ValueError, TypeError, RecursionError): #ValueError comprende JSON rotto e numeri enormi
            return {"status": "ERROR", "codice_errore": "JSON_NON_VALIDO"}
        if not isinstance(cmd, dict):
            return {"status": "ERROR", "codice_errore": "JSON_NON_VALIDO"}
        return self.esegui_comando(cmd)  

def messaggio_completo(dati): #Il messaggio e' finito se contiene un a capo o se e' gia' un JSON intero
    if b"\n" in dati:
        return True
    try:
        json.loads(dati)
        return True
    except (ValueError, RecursionError):
        return False

def gestisci_client(conn, addr, twin):
    with conn:
        conn.settimeout(5.0)  #Se per 5 secondi non arriva niente solleva eccezione
        dati = b""
        try:
            # TCP puo' spezzare il messaggio: leggo a pezzi finche' non e' completo (circa 4096 byte al massimo)
            while len(dati) <= 4096:
                pezzo = conn.recv(1024)
                if not pezzo:  # il client ha chiuso la connessione
                    break
                dati += pezzo
                if messaggio_completo(dati):
                    break
        except socket.timeout:
            pass  # elaboro quello che e' arrivato
        except OSError: #Errore di connessione
            logging.warning("Errore di connessione con %s", addr[0])
            return

        testo = dati.decode("utf-8", errors="replace") #Byte -> stringa
        if testo:
            risposta = twin.processa_json(testo)
        else:
            risposta = {"status": "ERROR", "codice_errore": "TIMEOUT"}

        # Registro chi ha mandato cosa e com'e' andata (%r evita righe di log falsificate)
        logging.info("da=%s comando=%r esito=%s", addr[0], testo[:200],
                     risposta.get("codice_errore", risposta["status"]))
        try:
            conn.sendall(json.dumps(risposta).encode("utf-8")) #Dizionario -> testo JSON -> byte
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
        thread = threading.Thread( #Un thread per ogni client, per gestirne più di uno insieme
            target = gestisci_client,
            args = (conn, addr, twin),
            daemon = True  # Si chiude quando termina il programma principale
        )
        thread.start()

if __name__ == "__main__":
    avvia_server()