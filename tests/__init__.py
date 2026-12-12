"""Temel testler: ağ ve veritabanı gerektirmez. Çalıştırma: python -m unittest discover -s tests -t ."""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
for p in (ROOT, ROOT / "scripts"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
