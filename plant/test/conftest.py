# aggiunge la cartella plant/ al sys.path prima dei test, così pytest può importare digital_twin.py da qualsiasi directory di avvio.
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))