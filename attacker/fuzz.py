"""
FUZZ TEST - collaudo della gestione input malformati sul proxy NIDS

I messaggi strutturati sono firmati correttamente con firma.py al momento
dell'invio (generazione lazy), cosi' il timestamp resta sempre entro la
finestra anti-replay (±5s) e l'anomalia arriva davvero ai controlli
successivi all'autenticazione.
I casi con dati non strutturati (JSON rotto, bytes a caso, JSON che e'
una lista o un numero) restano senza firma: non hanno una forma a cui
applicarla.
"""

import os
import socket
import json
import time
from firma import costruisci_messaggio

HOST = os.getenv("PROXY_HOST", "127.0.0.1")
PORT = int(os.getenv("PROXY_PORT", 5000))

MITTENTE = "cabina_residenziale"
TARGET_NORMALE = "cabina_residenziale"   # nodo reale


def invia_payload(payload_bytes, timeout=5):
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(timeout)
    try:
        sock.connect((HOST, PORT))
        sock.sendall(payload_bytes)
        risposta = sock.recv(4096)
        if risposta:
            return "RISPOSTA", risposta.decode("utf-8", errors="replace")
        else:
            return "CHIUSA_SENZA_RISPOSTA", None
    except ConnectionRefusedError:
        return "RIFIUTATA", None
    except socket.timeout:
        return "TIMEOUT", None
    except OSError as e:
        return "ERRORE", str(e)
    finally:
        sock.close()


def bytes_messaggio(messaggio, con_newline=True):
    testo = json.dumps(messaggio)
    if con_newline:
        testo += "\n"
    return testo.encode("utf-8")


def costruisci_casi():
    casi = []

    # 1. JSON completamente rotto (nessuna struttura da firmare)
    casi.append(("JSON con sintassi rotta", b'{"mittente": "cabina_residenziale", "target":'))

    # 2. JSON vuoto (mittente assente -> bloccato prima della firma)
    casi.append(("JSON vuoto", b'{}\n'))

    # 3. Campi mancanti: mittente/seq/timestamp validi, ma azione e valore
    #    assenti dal messaggio. La firma viene calcolata con valore="0"
    #    (il default che il server stesso applica con .get("valore","0")),
    #    cosi' il pacchetto supera l'autenticazione e arriva al controllo
    #    che dovrebbe accorgersi dei campi del comando mancanti.
    casi.append((
        "Campi mancanti (azione/valore), firma valida",
        lambda: bytes_messaggio(costruisci_messaggio(
            MITTENTE, target=TARGET_NORMALE,
            includi_azione=False, includi_valore=False,
        )),
    ))

    # 4. Tipi di dato sbagliati: target e' una lista, valore e' un numero.
    casi.append((
        "Tipi di dato sbagliati, firma valida",
        lambda: bytes_messaggio(costruisci_messaggio(
            MITTENTE, target=["cabina_residenziale", "cabina_sportiva"],
            azione="SET_VOLTAGE", valore=20000,
        )),
    ))

    # 5. Valore enorme, firma valida sul valore enorme stesso.
    casi.append((
        "Valore enorme, firma valida",
        lambda: bytes_messaggio(costruisci_messaggio(
            MITTENTE, target=TARGET_NORMALE,
            azione="SET_VOLTAGE", valore="99999999999999999999",
        )),
    ))

    # 6. Valore negativo, firma valida.
    casi.append((
        "Valore negativo, firma valida",
        lambda: bytes_messaggio(costruisci_messaggio(
            MITTENTE, target=TARGET_NORMALE,
            azione="SET_VOLTAGE", valore="-5000",
        )),
    ))

    # 7. Valore non numerico, firma valida.
    casi.append((
        "Valore non numerico, firma valida",
        lambda: bytes_messaggio(costruisci_messaggio(
            MITTENTE, target=TARGET_NORMALE,
            azione="SET_VOLTAGE", valore="abcde",
        )),
    ))

    # 8. Azione inesistente, firma valida.
    casi.append((
        "Azione inesistente, firma valida",
        lambda: bytes_messaggio(costruisci_messaggio(
            MITTENTE, target=TARGET_NORMALE,
            azione="AZIONE_INVENTATA", valore="10",
        )),
    ))

    # 9. Target molto lungo (bloat per superare il buffer da 4096 byte).
    casi.append((
        "Target molto lungo (test buffer), firma valida",
        lambda: bytes_messaggio(costruisci_messaggio(
            MITTENTE, target="A" * 10000,
            azione="SET_VOLTAGE", valore="20000",
        )),
    ))

    # 10. Caratteri speciali / possibile injection DENTRO "valore", il campo
    #     che is_payload_malicious() controlla davvero nel codice del server.
    casi.append((
        "Injection nel campo valore, firma valida",
        lambda: bytes_messaggio(costruisci_messaggio(
            MITTENTE, target=TARGET_NORMALE,
            azione="SET_VOLTAGE", valore="'; DROP TABLE allarmi; --",
        )),
    ))

    # 11. Bytes binari casuali (nessuna struttura)
    casi.append(("Bytes binari casuali", bytes([0, 1, 2, 255, 254, 253, 10])))

    # 12. Pacchetto vuoto (nessuna struttura)
    casi.append(("Pacchetto vuoto", b""))

    # 13. JSON che e' una lista, non un oggetto (nessuna struttura da firmare)
    casi.append(("JSON che è una lista, non un oggetto", b'["mittente", "tester"]\n'))

    # 14. JSON che e' solo un numero (nessuna struttura da firmare)
    casi.append(("JSON che è solo un numero", b'12345\n'))

    # 15. Messaggio normale e valido, ma SENZA il terminatore \n finale
    casi.append((
        "Senza terminatore newline, firma valida",
        lambda: bytes_messaggio(
            costruisci_messaggio(
                MITTENTE, target=TARGET_NORMALE,
                azione="SET_VOLTAGE", valore="20000",
            ),
            con_newline=False,
        ),
    ))

    return casi


def main():
    casi = costruisci_casi()
    print(f"[*] Avvio fuzz test: {len(casi)} casi (mittente: {MITTENTE})\n")

    risultati = []
    for nome, generatore in casi:
        payload = generatore() if callable(generatore) else generatore
        esito, dettaglio = invia_payload(payload)
        risultati.append((nome, esito, dettaglio))
        riga = f"[{esito:22}] {nome}"
        if dettaglio:
            riga += f" -> {dettaglio[:160]}"
        print(riga)
        time.sleep(1.1)  # supera il RATE_LIMIT del proxy (1 secondo) tra un caso e l'altro

    print("\n===== RIEPILOGO FUZZ TEST =====")
    conteggi = {}
    for _, esito, _ in risultati:
        conteggi[esito] = conteggi.get(esito, 0) + 1
    for esito, n in conteggi.items():
        print(f"{esito:22}: {n}")


if __name__ == "__main__":
    main()