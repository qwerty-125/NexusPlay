"""Abre o Nexus Play sem janela de console (usado por "Iniciar com o Windows" e
pelos atalhos de jogos quando o app roda a partir do código-fonte)."""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from nexus_play.app import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(sys.argv))
