import os
import sqlite3

from flask import Flask, jsonify, render_template

app = Flask(__name__)

# Il database lo crea il proxy nella radice della repo
RADICE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_FILE = os.path.join(RADICE, "nids_log.db")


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


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8000, debug=True)
