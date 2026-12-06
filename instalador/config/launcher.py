"""Ponto de entrada do executável compilado (PyInstaller)."""

import sys

from nexus_play.app import main

if __name__ == "__main__":
    sys.exit(main())
