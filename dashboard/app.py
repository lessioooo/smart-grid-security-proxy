import os
import sqlite3
from datetime import datetime

from flask import Flask, jsonify, render_template, request

app = Flask(__name__)

# Il database lo crea il proxy nella radice della repo
RADICE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_FILE = os.environ.get("NIDS_DB", os.path.join(RADICE, "nids_log.db"))
STATO = {"stato_nodi": {}, "ospedale_alimentato": None, "aggiornato": None}


def leggi_allarmi(limite=50):
    # Se il file non esiste ancora, sqlite3.connect ne creerebbe uno vuoto:
    # lo evitiamo controllando prima.
    if not os.path.exists(DB_FILE):
        return []

    con = sqlite3.connect(DB_FILE)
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
    return jsonify(STATO)


@app.route("/api/stato", methods=["POST"])
def aggiorna_stato():
    dati = request.get_json(silent=True)
    if not isinstance(dati, dict) or not isinstance(dati.get("stato_nodi"), dict):
        return jsonify({"errore": "formato non valido"}), 400

    STATO["stato_nodi"] = {str(k): str(v)
                           for k, v in dati["stato_nodi"].items()}
    STATO["ospedale_alimentato"] = bool(dati.get("ospedale_alimentato"))
    STATO["aggiornato"] = datetime.now().strftime("%H:%M:%S")
    return jsonify({"ok": True})


if __name__ == "__main__":
    app.run(
        host=os.environ.get("DASHBOARD_HOST", "127.0.0.1"),
        port=8000,
        debug=os.environ.get("DASHBOARD_DEBUG", "1") == "1",
    )
