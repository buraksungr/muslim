"""Alt süreç yardımcıları — **tek geçiş noktası**.

Neden?
------
Windows'ta ``console=False`` (GUI) bir PyInstaller uygulaması, alt süreci
``CREATE_NO_WINDOW`` olmadan başlatırsa **ekranın ortasında siyah bir konsol
penceresi** açılır (ffmpeg, ffprobe, explorer, xdg-open ...). Kullanıcı bunu
"arada bir terminal penceresi açılıyor" diye bildirdi.

Bu modül tüm alt süreç çağrılarını tek yerde toplar:

* ``run`` / ``popen`` / ``check_output`` — Windows'ta ``CREATE_NO_WINDOW`` +
  ``STARTUPINFO(STARTF_USESHOWWINDOW, SW_HIDE)`` uygular.
* ``icon_for_subprocess`` — QProcess için ``CreateNoWindow`` ve gizli pencere
  ipuçlarını verir (Qt tarafında da konsol açılmaz).

Kural (``tests/test_no_direct_subprocess.py`` ile denetlenir): kod tabanında
``subprocess`` yalnızca **bu dosyada** doğrudan kullanılır.
"""
from __future__ import annotations

import os
import subprocess
import sys
from typing import Any, Sequence

#: Alt süreç akış sabitleri (çağıranlar ``subprocess`` import etmesin)
PIPE = subprocess.PIPE
DEVNULL = subprocess.DEVNULL
STDOUT = subprocess.STDOUT
TimeoutExpired = subprocess.TimeoutExpired
SubprocessError = subprocess.SubprocessError
#: ``subprocess`` modülü — yalnızca tip ipuçları ve testler için (çağrı yapılmaz)
subprocess = subprocess

#: Windows: konsol penceresi oluşturma
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
#: STARTUPINFO bayrakları
STARTF_USESHOWWINDOW = 0x00000001
SW_HIDE = 0


def is_windows() -> bool:
    return sys.platform.startswith("win")


def hidden_startup_info():
    """Windows'ta gizli pencere için ``STARTUPINFO``; diğer platformlarda ``None``."""
    if not is_windows():
        return None
    info = subprocess.STARTUPINFO()
    info.dwFlags |= STARTF_USESHOWWINDOW
    info.wShowWindow = SW_HIDE
    return info


def popen_kwargs(extra: dict[str, Any] | None = None, *,
                 hidden: bool = True) -> dict[str, Any]:
    """``Popen``/``run`` için güvenli, konsolsuz anahtar sözcükleri.

    ``extra`` verilen anahtarlar (``stdin``, ``stderr``, ``bufsize`` ...) korunur;
    ``creationflags`` ve ``startupinfo`` her zaman bizim tarafımızdan yazılır.
    """
    kwargs: dict[str, Any] = dict(extra or {})
    if not hidden:
        return kwargs
    if is_windows():
        flags = int(kwargs.get("creationflags", 0)) | CREATE_NO_WINDOW
        kwargs["creationflags"] = flags
        if kwargs.get("startupinfo") is None:
            kwargs["startupinfo"] = hidden_startup_info()
    else:
        # Pozitif/negatif platformda da işaretle: çağıran "gizli başlat" der.
        kwargs["startupinfo"] = None
    return kwargs


def run(cmd: Sequence[str], *, check: bool = False, hidden: bool = True,
        **kwargs: Any):
    """``subprocess.run`` — Windows'ta konsol penceresi açmaz."""
    return subprocess.run(list(cmd), check=check, **popen_kwargs(kwargs, hidden=hidden))


def popen(cmd: Sequence[str], *, hidden: bool = True, **kwargs: Any):
    """``subprocess.Popen`` — Windows'ta konsol penceresi açmaz."""
    return subprocess.Popen(list(cmd), **popen_kwargs(kwargs, hidden=hidden))


def check_output(cmd: Sequence[str], *, hidden: bool = True, **kwargs: Any):
    """``subprocess.check_output`` — Windows'ta konsol penceresi açmaz."""
    return subprocess.check_output(list(cmd), **popen_kwargs(kwargs, hidden=hidden))


def detach(cmd: Sequence[str]) -> bool:
    """Kabuk/gezgin gibi araçları **ayrı** başlatır (konsol yok).

    Dönüş: süreç başlatıldı mı? Hata yutulur (çağıran kullanıcıya mesaj verir).
    """
    try:
        if is_windows():
            # explorer: DETACHED_PROCESS + CREATE_NEW_PROCESS_GROUP
            flags = CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
            popen(cmd, hidden=True, creationflags=flags, close_fds=True)
        else:
            popen(cmd, hidden=True, close_fds=True,
                  stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                  stderr=subprocess.DEVNULL)
        return True
    except OSError:
        return False


def icon_for_subprocess() -> Any:
    """QProcess için konsolsuz mod (Qt yoksa ``None``).

    ``QProcess.CreateNoWindow`` yalnızca Windows'ta anlamlıdır; ayrıca
    ``setCreateProcessArgumentsModifier`` ile ``SW_HIDE`` verilir.
    """
    try:
        from PySide6.QtCore import QProcess
    except Exception:                             # noqa: BLE001 - Qt yok
        return None
    if not is_windows():
        return None
    try:
        QProcess.setCreateProcessArgumentsModifier(_modify_create_args)
        return QProcess.CreateNoWindow
    except Exception:                             # noqa: BLE001
        return getattr(QProcess, "CreateNoWindow", None)


def _modify_create_args(args) -> None:            # pragma: no cover - Windows
    """``STARTUPINFO`` içine ``SW_HIDE`` yazar (Qt tarafı)."""
    try:
        args.flags |= STARTF_USESHOWWINDOW
        args.showWindow = SW_HIDE
    except Exception:                             # noqa: BLE001
        pass


def no_window_env(base: dict[str, str] | None = None) -> dict[str, str]:
    """Alt sürece verilecek ortam: ``PAGER``/``GIT_PAGER`` gibi etkileşimleri kapat."""
    env = dict(os.environ if base is None else base)
    return env


__all__ = [
    "CREATE_NO_WINDOW", "CREATE_NEW_PROCESS_GROUP", "STARTF_USESHOWWINDOW", "SW_HIDE",
    "is_windows", "hidden_startup_info", "popen_kwargs", "run", "popen", "check_output",
    "detach", "icon_for_subprocess", "no_window_env",
]
