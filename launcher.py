"""PyInstaller giriş noktası (frozen .exe).

``python -m muslim_studio`` paket olarak çalışırken göreli importlar sorunsuzdur;
ancak PyInstaller betiği **script** olarak çalıştırdığı için ``muslim_studio/__main__.py``
içindeki ``from .config import ...`` satırları
``ImportError: attempted relative import with no known parent package`` verir.

Bu yüzden paket için bu ince başlatıcı kullanılır: kök paketi normal (mutlak)
importlarla yükler ve ``main()`` çağırır.

Konsolsuz (``console=False``) exe'de ``sys.stdout``/``sys.stderr`` **None**'dır.
Bu yüzden en başta (herhangi bir şeyi loglamaya çalışmadan önce) günlükçü kurulur
ve akışlar güvenli hedeflere bağlanır. Buradaki hiçbir adım istisna fırlatmaz:
başlangıç hatası kullanıcıya MessageBoxW ile gösterilir ve günlüğe yazılır.
"""
from __future__ import annotations

import sys
from pathlib import Path

#: ``--log DOSYA`` ile gelen günlük yolu (argparse'tan ÖNCE okunur)
_LOG_ARG: str | None = None


def _bootstrap_path() -> None:
    """Paket kökünü ``sys.path``'e ekle (frozen olmayan çalıştırmalar için)."""
    root = str(Path(__file__).resolve().parent)
    if root not in sys.path:
        sys.path.insert(0, root)


def _argv_log_path() -> str | None:
    """``--log DOSYA`` (veya ``--log=DOSYA``) değerini güvenle oku."""
    try:
        argv = sys.argv[1:]
        for i, item in enumerate(argv):
            if item == "--log" and i + 1 < len(argv):
                return argv[i + 1]
            if item.startswith("--log="):
                return item.split("=", 1)[1]
    except Exception:  # noqa: BLE001
        pass
    return None


def _fallback_crash_handler() -> None:
    """günlükçü kurulamadan çökersek: son çare MessageBox + geçici dosya."""
    import tempfile
    import traceback

    detail = traceback.format_exc()
    fallback = Path(tempfile.gettempdir()) / "MuslimStudio-crash.log"
    try:
        fallback.write_text(detail, encoding="utf-8", errors="replace")
    except OSError:
        fallback = None
    message = "Muslim Studio başlatılamadı.\n\n" + detail[-1200:]
    message += f"\n\nAyrıntı: {fallback}" if fallback else ""
    if sys.platform.startswith("win"):
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(  # type: ignore[attr-defined]
                None, message, "Muslim Studio — başlatma hatası", 0x10 | 0x40000)
            return
        except Exception:  # noqa: BLE001
            pass
    # Konsol varsa yaz (None ise sessizce yut)
    try:
        if sys.stderr is not None:
            sys.stderr.write(message + "\n")
    except Exception:  # noqa: BLE001
        pass


def _run() -> int:
    global _LOG_ARG

    # ---- 1) Günlükçü: sys.stdout/sys.stderr None olabilir, ÖNCE bu kurulur ----
    logging_setup = None
    try:
        _bootstrap_path()
        from muslim_studio import logging_setup as logging_setup_mod

        logging_setup = logging_setup_mod
        _LOG_ARG = _argv_log_path()
        logging_setup.setup_logging(_LOG_ARG)
        logging_setup.install_exception_hooks()
    except BaseException:  # noqa: BLE001 - günlükçü kurulamazsa da devam etmeyi dene
        _fallback_crash_handler()
        return 1

    logger = logging_setup.get_logger("launcher")
    try:
        logger.info("başlatıcı: argv=%r frozen=%s", sys.argv, getattr(sys, "frozen", False))
    except Exception:  # noqa: BLE001
        pass

    # ---- 2) Uygulama: tüm istisnalar günlüğe + MessageBox'a ----
    try:
        from muslim_studio.__main__ import main

        return int(main() or 0)
    except SystemExit as exc:  # argparse --help gibi
        code = exc.code if isinstance(exc.code, int) else 0
        return code
    except BaseException as exc:  # noqa: BLE001 - exe'nin sessizce ölmesini engelle
        detail = logging_setup.log_exception("Uygulama başlatılamadı", exc)
        try:
            logger.critical("Uygulama kapandı: %s", exc)
        except Exception:  # noqa: BLE001
            pass
        logging_setup.show_error_dialog(
            "Muslim Studio — hata",
            f"Uygulama başlatılamadı.\n\n{type(exc).__name__}: {exc}\n\n{detail[-1200:]}",
            logging_setup.current_log_path,
        )
        return 1


if __name__ == "__main__":
    sys.exit(_run())
