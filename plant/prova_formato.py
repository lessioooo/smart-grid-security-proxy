import socket
import json

# Stesso formato che il proxy vero manda al twin:
# target in MAIUSCOLO e valore come numero (float)
messaggio = {"target": "OSPEDALE", "azione": "TRIP_BREAKER", "valore": 1.0}

# Connessione al twin (deve essere gia' avviato in un altro terminale)
with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
    s.settimeout(5)  # non resta bloccato per sempre
    s.connect(("127.0.0.1", 5001))
    # l'a capo segna la fine del messaggio
    s.sendall(json.dumps(messaggio).encode("utf-8") + b"\n")
    print(s.recv(4096).decode("utf-8"))