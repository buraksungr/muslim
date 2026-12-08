"""PyInstaller giriş noktası (frozen .exe).

``python -m shorts_studio`` paket olarak çalışırken göreli importlar sorunsuzdur;
ancak PyInstaller betiği **script** olarak çalıştırdığı için ``shorts_studio/__main__.py``
içindeki ``from .config import ...`` satırları
``ImportError: attempted relative import with no known parent package`` verir.

Bu yüzden paket için bu ince başlatıcı kullanılır: kök paketi normal (mutlak)
importlarla yükler ve ``main()`` çağırır.
"""
from __future__ import annotations

import sys


def _run() -> int:
    from shorts_studio.__main__ import main

    return int(main() or 0)


if __name__ == "__main__":
    sys.exit(_run())
