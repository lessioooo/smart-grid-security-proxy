from digital_twin import SmartGridTwin

def comando(target, azione="TRIP_BREAKER", valore="1"): #Dizionario che il proxy invia al digital twin
    return {"target": target, "azione": azione, "valore": valore}

#--------TEST SULLA LOGICA DI RETE---------

def test_stato_iniziale(): #Stato iniziale di rete: tutti nodi chiusi, ospedale alimentato
    twin = SmartGridTwin()
    assert twin.ospedale_alimentato() is True

def test_apro_solo_nord_ospedale_alimentato(): #Apro solo la sottostazione nord, ospedale alimentato
    twin = SmartGridTwin()
    risposta = twin.esegui_comando(comando("sottostazione_nord"))
    assert risposta["status"] == "SUCCESS"
    assert risposta["ospedale_alimentato"] is True

def test_blackout_nord_e_sud(): #Apro sia la sottostazione nord che quella sud, ospedale non alimentato
    twin = SmartGridTwin()
    risposta = twin.esegui_comando(comando("sottostazione_nord"))
    assert risposta["status"] == "SUCCESS"
    risposta = twin.esegui_comando(comando("sottostazione_sud"))
    assert risposta["status"] == "SUCCESS"
    assert risposta["ospedale_alimentato"] is False

def test_ripristino(): #Dopo il blackout, chiudo la sud, ospedale alimentato
    twin = SmartGridTwin()
    risposta = twin.esegui_comando(comando("sottostazione_nord"))
    assert risposta["status"] == "SUCCESS"
    risposta = twin.esegui_comando(comando("sottostazione_sud"))
    assert risposta["status"] == "SUCCESS"
    risposta = twin.esegui_comando(comando("sottostazione_sud", "TRIP_BREAKER", "0"))
    assert risposta["status"] == "SUCCESS"  
    assert risposta["ospedale_alimentato"] is True

def test_centrale_aperta(): #Apro la centrale, ospedale non alimentato
    twin = SmartGridTwin()
    risposta = twin.esegui_comando(comando("centrale"))
    assert risposta["status"] == "SUCCESS"
    assert risposta["ospedale_alimentato"] is False

def test_ospedale_aperto(): #Apro l'ospedale, ospedale non alimentato
    twin = SmartGridTwin()
    risposta = twin.esegui_comando(comando("ospedale"))
    assert risposta["status"] == "SUCCESS"
    assert risposta["ospedale_alimentato"] is False

#--------TEST DI VALIDAZIONE---------

def test_azione_sconosciuta(): #Se ricevo un'azione sconosciuta, essa viene riconosciuta come tale, viene mandato errore specifico e ci si accerta che l'ospedale sia ancora alimentato
    twin = SmartGridTwin()
    risposta = twin.esegui_comando(comando("ospedale", azione="PIPPO"))
    assert risposta["status"] == "ERROR"
    assert risposta["codice_errore"] == "AZIONE_SCONOSCIUTA"
    assert twin.stato_nodi()["ospedale"] == "CHIUSO"

def test_valore_non_valido(): #Stesso principio: valore non valido, errore e ci si accerta che l'ospedale sia ancora alimentato
    twin = SmartGridTwin()
    risposta = twin.esegui_comando(comando("ospedale", valore = "7"))
    assert risposta["status"] == "ERROR"
    assert risposta["codice_errore"] == "VALORE_NON_VALIDO"
    assert twin.stato_nodi()["ospedale"] == "CHIUSO"

def test_valore_lista(): #Valore che non è una stringa (lista) viene bloccato come campo non valido e poi ci si accerta che l'ospedale sia ancora alimentato
    twin = SmartGridTwin()
    risposta = twin.esegui_comando(comando("ospedale",valore = ["1"]))
    assert risposta["status"] == "ERROR"
    assert risposta["codice_errore"] == "CAMPO_NON_VALIDO"
    assert twin.stato_nodi()["ospedale"] == "CHIUSO"

def test_nodo_inesistente(): #Se il nodo non esiste, viene mandato errore specifico e ci si accerta che nessun nodo venga toccato
    twin = SmartGridTwin()
    risposta = twin.esegui_comando(comando(target = "pippo"))
    assert risposta["status"] == "ERROR"
    assert risposta["codice_errore"] == "NODO_INESISTENTE"
    assert all (s == "CHIUSO" for s in twin.stato_nodi().values())

def test_json_non_valido(): #Se il json non esiste ('{pippo'), o non è dizionario ('5' e '[1,2]'), il json non è valido
    twin = SmartGridTwin()
    for testo in ['{pippo', '5', '[1, 2]']:
        risposta = twin.processa_json(testo)
        assert risposta["status"] == "ERROR"
        assert risposta["codice_errore"] == "JSON_NON_VALIDO"

def test_json_con_campi_extra(): #Se il json contiene campi extra, essi vengono ignorati e l'azione viene eseguita correttamente
    twin = SmartGridTwin()
    risposta = twin.processa_json('{"mittente": "x", "target": "sottostazione_nord", "azione": "TRIP_BREAKER", "valore": "1", "seq": 1 }')
    assert risposta["status"] == "SUCCESS"
    assert risposta["ospedale_alimentato"] is True

def test_campo_assente(): #Se manca un campo, l'errore è CAMPO_MANCANTE e nessun nodo viene toccato
    twin = SmartGridTwin()
    risposta = twin.esegui_comando({"target": "ospedale", "azione": "TRIP_BREAKER"})
    assert risposta["codice_errore"] == "CAMPO_MANCANTE"
    assert twin.stato_nodi()["ospedale"] == "CHIUSO"

def test_campo_tipo_sbagliato(): #Se un campo c'è ma non è testo (es. azione = 5), l'errore è CAMPO_NON_VALIDO
    twin = SmartGridTwin()
    risposta = twin.esegui_comando({"target": "ospedale", "azione": 5, "valore": "1"})
    assert risposta["codice_errore"] == "CAMPO_NON_VALIDO"

#--------TEST DI NORMALIZZAZIONE---------

def test_target_maiuscolo(): #Il proxy manda il target in MAIUSCOLO: il twin deve accettarlo
    twin = SmartGridTwin()  
    risposta = twin.esegui_comando(
        {"target": "OSPEDALE", "azione": "TRIP_BREAKER", "valore": "1"}
    )
    assert risposta["status"] == "SUCCESS"
    
def test_valore_float_intero(): #Il proxy manda il valore come float (1.0): deve diventare "1"
    twin = SmartGridTwin()
    risposta = twin.esegui_comando(
        {"target": "sottostazione_nord", "azione": "TRIP_BREAKER", "valore": 1.0}
    )
    assert risposta["status"] == "SUCCESS"
    assert risposta["stato_nodi"]["sottostazione_nord"] == "APERTO"

def test_valore_float_non_intero():
    twin = SmartGridTwin()
    risposta = twin.esegui_comando(
        {"target": "sottostazione_nord", "azione": "TRIP_BREAKER", "valore": 0.5}
    )
    assert risposta["status"] == "ERROR"
    assert risposta["codice_errore"] == "VALORE_NON_VALIDO"

def test_valore_bool_rifiutato():
    twin = SmartGridTwin()
    risposta = twin.esegui_comando(
        {"target": "sottostazione_nord", "azione": "TRIP_BREAKER", "valore": True}
    )
    assert risposta["status"] == "ERROR"
    assert risposta["codice_errore"] == "CAMPO_NON_VALIDO"

#--------TEST DI ROBUSTEZZA---------

def test_input_spazzatura_non_crasha(): #Se il twin riceve input strani, manda a schermo sempre ERROR
    twin = SmartGridTwin()
    spazzatura = ['', ' ', 'null', 'true', '"stringa"', '[]', '{}',
                  '{"target": null}', '{"target": 5, "azione": 5, "valore": 5}',
                  '\x00\xff', '{' * 1000, 'a' * 100000]
    for testo in spazzatura:
        risposta = twin.processa_json(testo)
        assert risposta["status"] == "ERROR"

def test_processa_json_non_stringa(): #Se il twin riceve un json che non è una stringa, manda ERROR
    twin = SmartGridTwin()
    assert twin.processa_json(None)["status"] == "ERROR"

def test_json_annidato_profondo(): #Se si prova a mandare un json annidato, il twin non crasha, manda ERROR
    twin = SmartGridTwin()
    assert twin.processa_json('[' * 100000)["status"] == "ERROR"

def test_numero_enorme_non_crasha(): #Se si riceve un numero di 5000 cifre, dà errore, non crash
    twin = SmartGridTwin()
    risposta = twin.processa_json('{"valore": ' + "1" * 5000 + "}")
    assert risposta["codice_errore"] == "JSON_NON_VALIDO"

#--------TEST DEI SET*---------

def test_set_frequency_valido():
    twin = SmartGridTwin()
    risposta = twin.esegui_comando(comando("centrale", "SET_FREQUENCY", 50.2))
    assert risposta["status"] == "SUCCESS"
    assert twin.grid.nodes["centrale"]["SET_FREQUENCY"] == 50.2

def test_set_frequency_fuori_range():
    twin = SmartGridTwin()
    risposta = twin.esegui_comando(
        {"target": "sottostazione_nord", "azione": "SET_FREQUENCY", "valore": 51}
    )
    assert risposta["status"] == "ERROR"
    assert risposta["codice_errore"] == "VALORE_FUORI_RANGE"

def test_set_voltage_fuori_range():
    twin = SmartGridTwin()
    risposta = twin.esegui_comando(
        {"target": "sottostazione_nord", "azione": "SET_VOLTAGE", "valore": 17000}
    )
    assert risposta["status"] == "ERROR"
    assert risposta["codice_errore"] == "VALORE_FUORI_RANGE"

def test_set_voltage_non_valido():
    twin = SmartGridTwin()
    risposta = twin.esegui_comando(
        {"target": "sottostazione_nord", "azione": "SET_VOLTAGE", "valore": "nan"}
    )
    assert risposta["status"] == "ERROR"
    assert risposta["codice_errore"] == "VALORE_NON_VALIDO"

def test_set_active_power_fuori_range():
    twin = SmartGridTwin()
    risposta = twin.esegui_comando(
        {"target": "sottostazione_nord", "azione": "SET_ACTIVE_POWER", "valore": 600}
    )
    assert risposta["status"] == "ERROR"
    assert risposta["codice_errore"] == "VALORE_FUORI_RANGE"

def test_set_voltage_nodo_scollegato():
    twin = SmartGridTwin()
    twin.esegui_comando(comando("sottostazione_nord", "TRIP_BREAKER", "1"))  # Scollego il nodo
    risposta = twin.esegui_comando(
        {"target": "sottostazione_nord", "azione": "SET_VOLTAGE", "valore": 20000}
    )
    assert risposta["status"] == "ERROR"
    assert risposta["codice_errore"] == "NODO_SCOLLEGATO"

def test_valori_limite_accettati(): #Gli estremi del range sono validi
    twin = SmartGridTwin()
    for valore in (49.5, 50.5):
        risposta = twin.esegui_comando(comando("centrale", "SET_FREQUENCY", valore))
        assert risposta["status"] == "SUCCESS"

def test_set_su_nodo_senza_corrente(): #La cabina è chiusa ma a monte è spento
    twin = SmartGridTwin()
    twin.esegui_comando(comando("sottostazione_nord"))
    risposta = twin.esegui_comando(comando("cabina_residenziale", "SET_VOLTAGE", 20000))
    assert risposta["codice_errore"] == "NODO_SCOLLEGATO"

def test_risposta_contiene_parametri(): #I valori impostati compaiono nella risposta
    twin = SmartGridTwin()
    risposta = twin.esegui_comando(comando("centrale", "SET_VOLTAGE", 20000))
    assert risposta["parametri"] == {"centrale": {"SET_VOLTAGE": 20000.0}}

def test_parametri_nodo_spento_nascosti(): #Un nodo aperto non mostra i valori impostati prima
    twin = SmartGridTwin()
    twin.esegui_comando(comando("sottostazione_nord", "SET_VOLTAGE", 20000))
    risposta = twin.esegui_comando(comando("sottostazione_nord"))  # apro il nodo
    assert "sottostazione_nord" not in risposta["parametri"]

    
#--------TEST DI LETTURA E SCADENZA---------

def test_read_state_non_modifica(): #La lettura restituisce lo stato senza cambiarlo
    twin = SmartGridTwin()
    twin.esegui_comando(comando("sottostazione_nord"))
    prima = twin.stato_nodi()
    risposta = twin.esegui_comando({"azione": "READ_STATE"})
    assert risposta["status"] == "SUCCESS"
    assert risposta["stato_nodi"] == prima == twin.stato_nodi()

def test_comando_scaduto(): #Un comando arrivato in ritardo non viene eseguito
    twin = SmartGridTwin()
    risposta = twin.esegui_comando({**comando("sottostazione_nord"), "scade": 1.0})
    assert risposta["codice_errore"] == "COMANDO_SCADUTO"
    assert twin.stato_nodi()["sottostazione_nord"] == "CHIUSO"