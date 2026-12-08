"""Günlükleme ve güvenli başlangıç.

Konsolsuz (``console=False``) PyInstaller paketinde ``sys.stdout`` ve
``sys.stderr`` **None**'dır. Bu modül:

* ``%LOCALAPPDATA%\\MuslimStudio\\logs\\app.log`` dosyasına döner (rotating) yazı yazar,
* ``sys.stdout``/``sys.stderr`` None ise bunları aynı günlüğe yönlendirir
  (``faulthandler``, ``print``, alt süreçler ve üçüncü parti kodlar çökmesin),
* yakalanmamış istisnaları günlüğe yazar ve kullanıcıya
  ``MessageBoxW`` ile okunabilir bir hata penceresi gösterir,
* ``SETUP_LOG_DIR``/``--log`` ile farklı bir günlük klasörü kullanılabilir
  (CI kurulum testleri bunu kullanır).

Tasarım kuralı: **bu modülde hiçbir satır istisna fırlatmamalı.** Uygulamanın
açılmama sebebi günlükçü olmamalı; her adım kendi içinde yutulur.
"""
from __future__ import annotations

import logging
import logging.handlers
import os
import sys
import traceback
from pathlib import Path

LOGGER_NAME = "muslim_studio"
LOG_FILE_NAME = "app.log"
MAX_BYTES = 2 * 1024 * 1024
BACKUP_COUNT = 3
_configured = False
#: Aktif günlük dosyasının yolu (hata penceresinde gösterilir)
current_log_path: Path | None = None


# --------------------------------------------------------------------------- #
# Klasörler
# --------------------------------------------------------------------------- #
def is_windows() -> bool:
    return sys.platform.startswith("win")


def app_data_root() -> Path:
    """Ayarlar ve projeler: ``%APPDATA%\\MuslimStudio``.

    Program klasörüne **hiçbir zaman** yazılmaz (kurulum klasörü salt okunur
    olabilir). ``MUSLIM_STUDIO_HOME`` ortam değişkeni testler için geçersiz kılar.
    """
    env = os.environ.get("MUSLIM_STUDIO_HOME")
    if env:
        return Path(env).expanduser()
    if is_windows():
        base = os.environ.get("APPDATA") or os.environ.get("USERPROFILE")
        if base:
            target = Path(base) / "MuslimStudio"
            migrate_legacy_data(target)
            return target
    # Windows dışı (geliştirme) ve APPDATA yoksa
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base) if base else Path.home() / ".config"
    return root / "MuslimStudio"


def migrate_legacy_data(target: Path | None = None) -> bool:
    """Eski "Shorts Studio" verisini yeni klasöre **bir kez** taşır.

    v1.1.0'da uygulama adı değişti (``%APPDATA%\\ShortsStudio`` →
    ``%APPDATA%\\MuslimStudio``). Kullanıcı API anahtarlarını, arka plan ve
    müzik kütüphanesini kaybetmesin diye:

    * Eski klasör varsa ve yeni klasörde ``config.json`` yoksa → kopyala.
    * Şema/sürüm damgası yazılır (``migrated_from``) ki ikinci kez çalışmasın.
    * Eski klasör **silinmez** (kullanıcı verisi); yalnızca kopyalanır.
    * Hata olursa sessizce yeni klasörle devam edilir (uygulama açılır).
    """
    import shutil

    if target is None:
        base = os.environ.get("APPDATA") or os.environ.get("USERPROFILE")
        target = Path(base) / "MuslimStudio" if base else None
    if target is None:
        return False
    marker = target / "migrated_from.json"
    old = target.parent / "ShortsStudio"
    try:
        if marker.exists() or not old.is_dir():
            return False
        if (target / "config.json").exists():
            # Kullanıcı zaten yeni sürümü kullanmış: dokunma, yalnızca işaretle
            marker.write_text('{"from": "ShortsStudio", "action": "skipped"}', encoding="utf-8")
            return False
        target.mkdir(parents=True, exist_ok=True)
        copied = 0
        for source in old.rglob("*"):
            if not source.is_file():
                continue
            rel = source.relative_to(old)
            dest = target / rel
            if dest.exists():
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.copy2(source, dest)
                copied += 1
            except OSError:
                continue
        marker.write_text(
            '{"from": "ShortsStudio", "action": "copied", "files": %d}' % copied,
            encoding="utf-8")
        return copied > 0
    except OSError:
        return False


def local_app_data_root() -> Path:
    """Günlükler (ve isteğe bağlı önbellek): ``%LOCALAPPDATA%\\MuslimStudio``."""
    env = os.environ.get("MUSLIM_STUDIO_HOME")
    if env:
        return Path(env).expanduser()
    if is_windows():
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        if base:
            return Path(base) / "MuslimStudio"
    base = os.environ.get("XDG_STATE_HOME")
    root = Path(base) if base else Path.home() / ".local" / "state"
    return root / "MuslimStudio"


def logs_dir() -> Path:
    """Günlük klasörü. ``SETUP_LOG_DIR`` (kurulum testleri) önceliklidir."""
    env = os.environ.get("SETUP_LOG_DIR")
    path = Path(env).expanduser() if env else local_app_data_root() / "logs"
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        # Son çare: geçici klasör
        import tempfile

        path = Path(tempfile.gettempdir()) / "MuslimStudio" / "logs"
        try:
            path.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
    return path


# --------------------------------------------------------------------------- #
# stdout/stderr köprüsü
# --------------------------------------------------------------------------- #
class _LogStream:
    """``sys.stdout``/``sys.stderr`` yerine geçen, günlüğe yazan akış.

    Konsolsuz exe'de ``print()`` veya ``sys.stderr.write()`` çağrıları böylece
    ``AttributeError``/``NoneType`` hatası vermez.
    """

    def __init__(self, level: int, name: str) -> None:
        self._level = level
        self._name = name

    def write(self, text: str) -> int:  # noqa: D401 - akış arayüzü
        if not text:
            return 0
        for line in str(text).splitlines():
            if line.strip():
                logging.getLogger(LOGGER_NAME).log(self._level, "[%s] %s", self._name, line)
        return len(text)

    def flush(self) -> None:
        for handler in logging.getLogger(LOGGER_NAME).handlers:
            try:
                handler.flush()
            except Exception:  # noqa: BLE001
                pass

    def isatty(self) -> bool:
        return False

    def fileno(self) -> int:  # pragma: no cover - bazı kütüphaneler sorar
        raise OSError("günlük akışının dosya tanımlayıcısı yok")

    def writable(self) -> bool:
        return True

    def readable(self) -> bool:
        return False


def _rotate_too_big(path: Path) -> None:
    """Açılışta çok büyümüş günlüğü döndür (bozuk kalmasın)."""
    try:
        if path.exists() and path.stat().st_size > MAX_BYTES * (BACKUP_COUNT + 1):
            for i in range(BACKUP_COUNT, 0, -1):
                src = path.with_suffix(path.suffix + f".{i}")
                dst = path.with_suffix(path.suffix + f".{i + 1}")
                if src.exists():
                    if dst.exists():
                        dst.unlink()
                    src.replace(dst)
            path.replace(path.with_suffix(path.suffix + ".1"))
    except OSError:
        pass


def setup_logging(log_file: str | Path | None = None, *, force: bool = False) -> Path | None:
    """Günlükçüyü kur. Asla istisna fırlatmaz; günlük yolunu döndürür."""
    global _configured, current_log_path

    logger = logging.getLogger(LOGGER_NAME)
    if _configured and not force:
        return current_log_path

    path: Path | None = None
    try:
        target = Path(log_file).expanduser() if log_file else logs_dir() / LOG_FILE_NAME
        if not target.is_absolute():
            target = Path.cwd() / target
        target.parent.mkdir(parents=True, exist_ok=True)
        _rotate_too_big(target)
        path = target

        # Dosya işleyicisi UTF-8; Windows'ta da Türkçe karakterler bozulmaz.
        handler = logging.handlers.RotatingFileHandler(
            str(path), maxBytes=MAX_BYTES, backupCount=BACKUP_COUNT,
            encoding="utf-8", errors="replace", delay=False,
        )
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)-7s %(name)s: %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        ))
        logger.setLevel(logging.DEBUG)
        for old in list(logger.handlers):
            logger.removeHandler(old)
            try:
                old.close()
            except Exception:  # noqa: BLE001
                pass
        logger.addHandler(handler)
        logger.propagate = False
    except Exception:  # noqa: BLE001 - günlükçü uygulamayı düşürmemeli
        path = None

    # --- stdout/stderr None ise günlüğe köprüle ---
    # Konsolsuz exe'de bunlar None'dır; faulthandler.enable() bile hata verir.
    try:
        if sys.stdout is None:
            sys.stdout = _LogStream(logging.INFO, "stdout")  # type: ignore[assignment]
        if sys.stderr is None:
            sys.stderr = _LogStream(logging.ERROR, "stderr")  # type: ignore[assignment]
    except Exception:  # noqa: BLE001
        pass

    try:
        import faulthandler

        if path is not None:
            # Dosya tanımlayıcısına doğrudan yaz: Python çökerse (segfault) de iz kalır.
            stream = open(path, "a", encoding="utf-8", errors="replace")  # noqa: SIM115
            faulthandler.enable(file=stream, all_threads=True)
        else:
            faulthandler.enable()
    except Exception:  # noqa: BLE001 - faulthandler desteklenmiyorsa devam
        pass

    current_log_path = path
    _configured = True
    if path is not None:
        try:
            logger.info("=" * 60)
            logger.info("Muslim Studio oturumu başladı (pid=%s, python=%s)",
                        os.getpid(), sys.version.split()[0])
            logger.info("Günlük: %s", path)
        except Exception:  # noqa: BLE001
            pass
    return path


def get_logger(name: str | None = None) -> logging.Logger:
    return logging.getLogger(f"{LOGGER_NAME}.{name}" if name else LOGGER_NAME)


# --------------------------------------------------------------------------- #
# Kullanıcıya hata gösterme
# --------------------------------------------------------------------------- #
def log_line(message: str) -> None:
    """Günlük dosyasına düz satır yazar (konsolsuz exe'de de görünür)."""
    try:
        logging.getLogger("muslim_studio").info(message)
    except Exception:  # noqa: BLE001 - günlük asla çökertmez
        pass


def log_exception(message: str, exc: BaseException | None = None) -> str:
    """İstisnayı günlüğe yazar, metnini döndürür."""
    detail = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)) if exc \
        else traceback.format_exc()
    try:
        get_logger("crash").error("%s\n%s", message, detail)
    except Exception:  # noqa: BLE001
        pass
    return detail


def show_error_dialog(title: str, body: str, log_path: Path | None = None) -> None:
    """Okunabilir hata penceresi göster (Windows: MessageBoxW, diğer: Tk/Qt)."""
    text = body.strip()
    if log_path:
        text += f"\n\nGünlük dosyası:\n{log_path}"
    else:
        text += f"\n\nGünlük klasörü:\n{logs_dir()}"
    text += "\n\nBu pencereyi kapatabilirsiniz; uygulama kapanacak."

    if is_windows():
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(  # type: ignore[attr-defined]
                None, text, title, 0x10 | 0x40000)  # MB_ICONERROR | MB_TOPMOST
            return
        except Exception:  # noqa: BLE001
            pass
    # Windows dışı / MessageBox başarısız: sessizce günlüğe düş
    try:
        get_logger("crash").error("%s\n%s", title, text)
    except Exception:  # noqa: BLE001
        pass


def install_exception_hooks() -> None:
    """``sys.excepthook`` + ``threading.excepthook``: çökme yerine günlük + pencere."""

    def _hook(exc_type, exc, tb) -> None:
        detail = "".join(traceback.format_exception(exc_type, exc, tb))
        try:
            get_logger("crash").critical("Yakalanmamış istisna\n%s", detail)
        except Exception:  # noqa: BLE001
            pass
        show_error_dialog(
            "Muslim Studio — beklenmeyen hata",
            f"{exc_type.__name__}: {exc}\n\n{detail[-1200:]}",
            current_log_path,
        )

    def _thread_hook(args) -> None:
        detail = "".join(traceback.format_exception(
            args.exc_type, args.exc_value, args.exc_traceback))
        try:
            get_logger("crash").critical("İş parçacığında istisna (%s)\n%s",
                                         getattr(args.thread, "name", "?"), detail)
        except Exception:  # noqa: BLE001
            pass

    try:
        sys.excepthook = _hook
    except Exception:  # noqa: BLE001
        pass
    try:
        import threading

        threading.excepthook = _thread_hook
    except Exception:  # noqa: BLE001
        pass
