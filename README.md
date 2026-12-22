# smart-grid-security-proxy

Gateway di sicurezza in linea per una smart grid simulata: ispeziona i comandi SCADA in JSON
e inoltra al digital twin solo quelli leciti, senza mai isolare l'ospedale.

## Avvio

    cp .env.example .env          # poi sostituisci le chiavi di esempio
    docker compose up -d --build  # plant, proxy e dashboard (http://127.0.0.1:8000)

## Strumenti

    docker compose run --rm console
    docker compose run --rm tester python attacco.py --thread 50 --giri 10
    docker compose run --rm tester python edge_case.py
    docker compose run --rm tester python fuzz.py

## Test automatici (Python 3.11 o superiore)

    pip install -r requirements.txt
    python -m pytest

## Semplificazioni rispetto a un impianto reale

- Nessun calcolo di flusso di potenza: conta solo se esiste un percorso di nodi chiusi.
- Messaggi JSON su TCP al posto di Modbus TCP.
- Proxy e plant devono avere l'orologio allineato: i comandi hanno una scadenza.
