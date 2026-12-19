import networkx as nx

CHIUSO = "CHIUSO"
APERTO = "APERTO"

NODI = [
    "centrale", "sottostazione_nord", "sottostazione_sud",
    "cabina_residenziale", "cabina_scolastica",
    "cabina_commerciale", "cabina_sportiva", "ospedale",
]

ARCHI = [
    ("centrale", "sottostazione_nord"),
    ("centrale", "sottostazione_sud"),
    ("sottostazione_nord", "cabina_residenziale"),
    ("sottostazione_nord", "cabina_scolastica"),
    ("sottostazione_nord", "ospedale"),
    ("sottostazione_sud", "cabina_commerciale"),
    ("sottostazione_sud", "cabina_sportiva"),
    ("sottostazione_sud", "ospedale"),
]

GRAFO = nx.DiGraph()
GRAFO.add_nodes_from(NODI)
GRAFO.add_edges_from(ARCHI)


def ospedale_alimentato(stati):
    """stati: dict {nodo: CHIUSO/APERTO}. True se esiste un percorso di nodi chiusi centrale -> ospedale."""
    chiusi = [n for n in GRAFO.nodes if stati.get(n) == CHIUSO]
    sotto = GRAFO.subgraph(chiusi)
    if "centrale" not in sotto or "ospedale" not in sotto:
        return False
    return nx.has_path(sotto, "centrale", "ospedale")