import os
import sqlite3
import threading
from datetime import datetime

from flask import Flask, jsonify, render_template, request

app = Flask(__name__)

# Il database lo crea il proxy nella radice della repo
RADICE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_FILE = os.environ.get("NIDS_DB", os.path.join(RADICE, "nids_log.db"))
STATO = {"stato_nodi": {}, "ospedale_alimentato": None,
         "parametri": {}, "aggiornato": None}
# Flask serve piu' richieste in thread diversi: il lock protegge STATO
LOCK_STATO = threading.Lock()


def leggi_allarmi(limite=50):
    # Se il file non esiste ancora, sqlite3.connect ne creerebbe uno vuoto:
    # lo evitiamo controllando prima.
    if not os.path.exists(DB_FILE):
        return []

    try:
        # Sola lettura (la dashboard non deve poter modificare gli allarmi);
        # il timeout evita errori se il proxy sta scrivendo nello stesso istante
        con = sqlite3.connect(f"file:{DB_FILE}?mode=ro", uri=True, timeout=5.0)
    except sqlite3.Error:
        return []
    con.row_factory = sqlite3.Row
    try:
        righe = con.execute(
            "SELECT id, timestamp, ip_sorgente, target, azione, motivo "
            "FROM allarmi ORDER BY id DESC LIMIT ?",
            (limite,),
        ).fetchall()
    except sqlite3.Error:
        return []
    finally:
        con.close()

    return [dict(riga) for riga in righe]


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/api/allarmi")
def api_allarmi():
    return jsonify(leggi_allarmi())


@app.route("/api/stato", methods=["GET"])
def leggi_stato():
    with LOCK_STATO:
        copia = dict(STATO)
    return jsonify(copia)


@app.route("/api/stato", methods=["POST"])
def aggiorna_stato():
    dati = request.get_json(silent=True)
    if not isinstance(dati, dict) or not isinstance(dati.get("stato_nodi"), dict):
        return jsonify({"errore": "formato non valido"}), 400

    stato_nodi = {str(k): str(v) for k, v in dati["stato_nodi"].items()}
    ospedale = bool(dati.get("ospedale_alimentato"))

    # Parametri elettrici {nodo: {SET_*: numero}}: tengo solo numeri
    parametri = {}
    grezzi = dati.get("parametri")
    if isinstance(grezzi, dict):
        for nodo, valori in grezzi.items():
            if isinstance(valori, dict):
                puliti = {str(k): v for k, v in valori.items()
                          if isinstance(v, (int, float)) and not isinstance(v, bool)}
                if puliti:
                    parametri[str(nodo)] = puliti

    with LOCK_STATO:
        STATO["stato_nodi"] = stato_nodi
        STATO["ospedale_alimentato"] = ospedale
        STATO["parametri"] = parametri
        STATO["aggiornato"] = datetime.now().strftime("%H:%M:%S")
    return jsonify({"ok": True})


if __name__ == "__main__":
    app.run(
        host=os.environ.get("DASHBOARD_HOST", "127.0.0.1"),
        port=8000,
        debug=os.environ.get("DASHBOARD_DEBUG", "1") == "1",
    )
