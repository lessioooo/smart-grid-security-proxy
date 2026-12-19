"""
FUZZ TEST - collaudo della gestione input malformati sul proxy NIDS (127.0.0.1:5000)

Manda una serie di pacchetti "anomali" (JSON rotto, campi mancanti,
tipi sbagliati, stringhe strane) e controlla come reagisce il server:
se risponde con un errore gestito, se non risponde, se chiude la
connessione, o se il server va in crash (in quel caso lo vedi nel suo
terminale, non in questo script).
"""

import socket
import json
import time
from firma import costruisci_messaggio

HOST = "127.0.0.1"
PORT = 5000

MITTENTE = "cabina_residenziale"   # <-- deve essere una chiave di MAPPA_CHIAVI in firma_utils.py
TARGET_NORMALE = "nodo1"


def invia_payload(payload_bytes, timeout=3):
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

    # 3. Campi mancanti: mittente/seq/timestamp validi, ma azione e valore assenti.
    #    La firma viene calcolata correttamente CON azione=None e valore=None,
    #    cosi' il pacchetto supera l'autenticazione e arriva al controllo che
    #    dovrebbe accorgersi che mancano i campi del comando vero e proprio.
    msg = costruisci_messaggio(MITTENTE, target=TARGET_NORMALE,
                                includi_azione=False, includi_valore=False)
    casi.append(("Campi mancanti (azione/valore), firma valida", bytes_messaggio(msg)))

    # 4. Tipi di dato sbagliati: target e' una lista, valore e' un numero.
    #    Firma calcolata su questi stessi valori anomali -> messaggio autentico
    #    ma strutturalmente sbagliato: testa la validazione dei tipi A VALLE
    #    dell'autenticazione.
    msg = costruisci_messaggio(MITTENTE, target=["nodo1", "nodo2"], azione="SET_VOLTAGE", valore=20000)
    casi.append(("Tipi di dato sbagliati, firma valida", bytes_messaggio(msg)))

    # 5. Valore enorme, firma valida sul valore enorme stesso.
    msg = costruisci_messaggio(MITTENTE, target=TARGET_NORMALE, azione="SET_VOLTAGE", valore="99999999999999999999")
    casi.append(("Valore enorme, firma valida", bytes_messaggio(msg)))

    # 6. Valore negativo, firma valida.
    msg = costruisci_messaggio(MITTENTE, target=TARGET_NORMALE, azione="SET_VOLTAGE", valore="-5000")
    casi.append(("Valore negativo, firma valida", bytes_messaggio(msg)))

    # 7. Valore non numerico, firma valida.
    msg = costruisci_messaggio(MITTENTE, target=TARGET_NORMALE, azione="SET_VOLTAGE", valore="abcde")
    casi.append(("Valore non numerico, firma valida", bytes_messaggio(msg)))

    # 8. Azione inesistente, firma valida.
    msg = costruisci_messaggio(MITTENTE, target=TARGET_NORMALE, azione="AZIONE_INVENTATA", valore="10")
    casi.append(("Azione inesistente, firma valida", bytes_messaggio(msg)))

    # 9. Target molto lungo (bloat per superare il buffer da 1024 byte),
    #    firma calcolata su quel target lunghissimo.
    target_lungo = "A" * 10000
    msg = costruisci_messaggio(MITTENTE, target=target_lungo, azione="SET_VOLTAGE", valore="20000")
    casi.append(("Target molto lungo (test buffer), firma valida", bytes_messaggio(msg)))

    # 10. Caratteri speciali / possibile injection DENTRO "valore", il campo
    #     che is_payload_malicious() controlla davvero nel codice del server.
    #     Firma valida calcolata su questo stesso valore malevolo.
    valore_malevolo = "'; DROP TABLE allarmi; --"
    msg = costruisci_messaggio(MITTENTE, target=TARGET_NORMALE, azione="SET_VOLTAGE", valore=valore_malevolo)
    casi.append(("Injection nel campo valore, firma valida", bytes_messaggio(msg)))

    # 11. Bytes binari casuali (nessuna struttura)
    casi.append(("Bytes binari casuali", bytes([0, 1, 2, 255, 254, 253, 10])))

    # 12. Pacchetto vuoto (nessuna struttura)
    casi.append(("Pacchetto vuoto", b""))

    # 13. JSON che e' una lista, non un oggetto (nessuna struttura da firmare)
    casi.append(("JSON che è una lista, non un oggetto", b'["mittente", "tester"]\n'))

    # 14. JSON che e' solo un numero (nessuna struttura da firmare)
    casi.append(("JSON che è solo un numero", b'12345\n'))

    # 15. Messaggio normale e valido, ma SENZA il terminatore \n finale
    msg = costruisci_messaggio(MITTENTE, target=TARGET_NORMALE, azione="SET_VOLTAGE", valore="20000")
    casi.append(("Senza terminatore newline, firma valida", bytes_messaggio(msg, con_newline=False)))

    return casi


def main():
    casi = costruisci_casi()
    print(f"[*] Avvio fuzz test: {len(casi)} casi (mittente: {MITTENTE})\n")

    risultati = []
    for nome, payload in casi:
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