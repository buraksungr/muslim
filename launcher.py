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
from pathlib import Path


def _bootstrap_path() -> None:
    """Paket kökünü ``sys.path``'e ekle (frozen olmayan çalıştırmalar için)."""
    root = str(Path(__file__).resolve().parent)
    if root not in sys.path:
        sys.path.insert(0, root)


def _run() -> int:
    # Hata ayıklama: exe hiç açılmazsa (DLL/import sorunu) iz kalsın.
    # ``console=False`` olduğunda traceback kaybolur; bu yüzden her zaman yazılır.
    import faulthandler
    import traceback

    faulthandler.enable()
    log_path = None
    try:
        argv = sys.argv[1:]
        if "--log" in argv:
            log_path = Path(argv[argv.index("--log") + 1])
    except (ValueError, IndexError):
        log_path = None

    try:
        _bootstrap_path()
        from shorts_studio.__main__ import main

        return int(main() or 0)
    except BaseException:  # noqa: BLE001 - exe'nin sessizce ölmesini engelle
        detail = traceback.format_exc()
        try:
            sys.stderr.write(detail)
        except Exception:
            pass
        if log_path is not None:
            try:
                log_path.write_text(
                    "# Launcher coktu\n" + detail, encoding="utf-8", errors="replace")
            except OSError:
                pass
        return 1


if __name__ == "__main__":
    sys.exit(_run())
