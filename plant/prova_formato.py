import socket
import json

# Stesso formato che il proxy vero manda al twin:
# target in MAIUSCOLO e valore come numero (float)
messaggio = {"target": "OSPEDALE", "azione": "TRIP_BREAKER", "valore": 1.0}

# Connessione al twin (deve essere gia' avviato in un altro terminale)
s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s.connect(("127.0.0.1", 5001))

# Invio il JSON come testo codificato in byte
s.sendall(json.dumps(messaggio).encode("utf-8"))

# Leggo la risposta e la stampo
print(s.recv(4096).decode("utf-8"))
s.close()