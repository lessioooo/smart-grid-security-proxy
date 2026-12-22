import sqlite3
import threading
import os
DB_PATH = os.getenv("NIDS_DB", "nids_log.db")  # Percorso del database SQLite
lock = threading.Lock()
from datetime import datetime, timezone
# creazione database per il log degli ingressi dei pacchetti
def init_db():
    cartella = os.path.dirname(DB_PATH)
    if cartella:
        os.makedirs(cartella, exist_ok=True)  # Crea la cartella se non esiste
    con = sqlite3.connect(DB_PATH, timeout=5.0)
    cur = con.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS allarmi(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            ip_sorgente TEXT NOT NULL,
            target TEXT NOT NULL,
            azione TEXT NOT NULL,
            motivo TEXT NOT NULL
    
        )
    """)
    con.commit()
    con.close()
# funzione che aggiunge al log gli ingressi malevoli
def log_allarme(ip_sorgente, target, azione, motivo):
    with lock: # Assicura che solo un thread alla volta possa accedere a questa sezione 
        con = None 
        try:
            timestamp_attuale = datetime.now(timezone.utc).isoformat(timespec="seconds")
            con = sqlite3.connect(DB_PATH,timeout=5.0)
            cur = con.cursor()
            cur.execute(
            "INSERT INTO allarmi (timestamp, ip_sorgente, target, azione, motivo) VALUES (?, ?, ?, ?, ?)",
            (timestamp_attuale, ip_sorgente, target, azione, motivo))
            con.commit()
        except sqlite3.Error as e:
            print(f"[!] Errore durante l'inserimento nel database: {e}")
        finally:
            if con:
                con.close()

# In fondo a logger.py
init_db()
print("[*] Motore SQLite inizializzato (Tabella 'allarmi' pronta).")
