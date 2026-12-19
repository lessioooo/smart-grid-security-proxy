import matplotlib.pyplot as plt
import networkx as nx
from digital_twin import SmartGridTwin


def visualizza_topologia(grid, output_path="topologia_grid.png"):
    """Genera e salva un plot visivo della topologia della Smart Grid (8 nodi, 8 archi)."""
    plt.figure(figsize=(14, 7), facecolor="white")

    # Disposizione su 4 colonne: sorgente -> sottostazioni -> cabine -> ospedale
    posizioni = {
        "centrale": (0.0, 2.0),
        "sottostazione_nord": (1.2, 3.2),
        "sottostazione_sud": (1.2, 0.8),
        "cabina_residenziale": (2.5, 5.0),
        "cabina_scolastica": (2.5, 3.6),
        "cabina_commerciale": (2.5, 0.4),
        "cabina_sportiva": (2.5, -1.0),
        "ospedale": (3.8, 2.0),
    }

    colori_nodi = []
    for _, dati in grid.nodes(data=True):
        tipo = dati.get("tipo")
        if tipo == "sorgente":
            colori_nodi.append("#2ecc71")  # Verde: centrale
        elif tipo == "critico":
            colori_nodi.append("#e74c3c")  # Rosso: ospedale
        elif tipo == "transito":
            colori_nodi.append("#2980b9")  # Blu scuro: sottostazioni
        else:
            colori_nodi.append("#5dade2")  # Azzurro: cabine di carico

    nx.draw_networkx_nodes(
        grid,
        pos=posizioni,
        node_color=colori_nodi,
        node_size=5200,
        edgecolors="black",
        linewidths=1.5,
    )

    nx.draw_networkx_edges(
        grid,
        pos=posizioni,
        edge_color="#7f8c8d",
        width=2.0,
        arrows=True,
        arrowsize=18,
        arrowstyle="-|>",
        min_source_margin=42,
        min_target_margin=42,
    )

    # Il "_" diventa un a capo, cosi' i nomi stanno nei cerchi
    etichette = {nome: nome.replace("_", "\n") for nome in grid.nodes}

    nx.draw_networkx_labels(
        grid,
        labels=etichette,
        pos=posizioni,
        font_size=7,
        font_weight="bold",
        font_color="white",
    )

    plt.title(
        "Digital Twin - Topologia Smart Grid (8 nodi)",
        fontsize=14,
        fontweight="bold",
        pad=15,
    )
    plt.axis("off")
    plt.tight_layout()

    plt.savefig(output_path, dpi=300, bbox_inches="tight")
    print(f"\n[EXPORT] Immagine salvata come '{output_path}'.")
    plt.show()


if __name__ == "__main__":
    twin = SmartGridTwin()
    visualizza_topologia(twin.grid)