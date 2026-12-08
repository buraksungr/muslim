"""Yol yönetimi ve yerel ayar dosyası.

Hiçbir API anahtarı kodda sabit değildir. Anahtarlar kullanıcının makinesinde
``%APPDATA%\\MuslimStudio\\config.json`` (Windows) altında tutulur.

Kurallar:
  * **Ayarlar/projeler** → ``%APPDATA%\\MuslimStudio`` (program klasörüne asla
    yazılmaz; kurulum klasörü salt okunur olabilir).
  * **Günlükler** → ``%LOCALAPPDATA%\\MuslimStudio\\logs`` (bkz. ``logging_setup``).
  * ``MUSLIM_STUDIO_HOME`` ortam değişkeni tüm kullanıcı verisi yolunu değiştirir
    (testler ve CI bunu kullanır).
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path


def is_frozen() -> bool:
    """PyInstaller ile paketlenmiş mi?"""
    return bool(getattr(sys, "frozen", False))


def bundle_dir() -> Path:
    """Salt-okunur varlıkların (assets/) bulunduğu dizin."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent))
    return Path(__file__).resolve().parent.parent


def app_home() -> Path:
    """Kullanıcı verilerinin (ayar, arka plan, çıktı) tutulduğu yazılabilir dizin.

    Windows'ta ``%APPDATA%\\MuslimStudio``. Paketlenmiş olsun olmasın aynı yer
    kullanılır: program klasörü (``Program Files`` / ``%LOCALAPPDATA%\\Programs``)
    salt okunur olabilir. Geliştirme sırasında da bu yol geçerlidir.
    """
    from muslim_studio.logging_setup import app_data_root

    home = app_data_root()
    try:
        home.mkdir(parents=True, exist_ok=True)
    except OSError:
        # Son çare: geçici klasör (yine de çalışsın)
        import tempfile

        home = Path(tempfile.gettempdir()) / "MuslimStudio"
        home.mkdir(parents=True, exist_ok=True)
    return home


def ensure_dir(path: str | Path) -> Path:
    p = Path(path).expanduser()
    p.mkdir(parents=True, exist_ok=True)
    return p


ASSETS_DIR = bundle_dir() / "assets"
FONTS_DIR = ASSETS_DIR / "fonts"


def backgrounds_dir() -> Path:
    return ensure_dir(app_home() / "backgrounds")


def cache_dir() -> Path:
    return ensure_dir(app_home() / "cache")


def default_output_dir() -> Path:
    return ensure_dir(app_home() / "output")


def config_path() -> Path:
    return app_home() / "config.json"


# --------------------------------------------------------------------------- #
# Ayar dosyası
# --------------------------------------------------------------------------- #
DEFAULT_SETTINGS: dict = {
    # --- API anahtarları (asla kodda sabit değil) ---
    "cloudflare_account_id": "",
    "cloudflare_api_token": "",
    # Model adları koda sabitlenmez; boş bırakılırsa otomatik seçilir.
    "cloudflare_model": "",          # boş → flux-1-schnell
    "gemini_api_key": "",            # ilk anahtar (eski alan; liste ile eşitlenir)
    "gemini_api_keys": [],           # çoklu anahtar: [{key, label, status, ...}]
    "gemini_model": "",              # boş → modeller listesinden otomatik seçim
    "freesound_api_key": "",         # telifsiz müzik araması (opsiyonel, ücretsiz)
    # --- Yollar ---
    "output_dir": str(default_output_dir()),
    "last_project_dir": "",
    # --- Video varsayılanları ---
    "last_background_prompt": (
        "cinematic warm amber lit ancient stone archway with an open wooden studded door, "
        "glowing hanging brass lanterns, soft sunlight rays from the doorway, dust particles, "
        "empty space on the right for text, vertical composition, no text, no people"
    ),
    "default_duration": 17,
    # --- Görünüm ---
    "window_geometry": "",
    "preview_quality": "standard",   # fast | standard | sharp (video proxy)
}


def load_settings() -> dict:
    """Ayar dosyasını okur; eksik anahtarlar varsayılanla tamamlanır."""
    data = dict(DEFAULT_SETTINGS)
    path = config_path()
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                data.update({k: loaded[k] for k in loaded})
        except (OSError, ValueError):
            # Bozuk ayar dosyası uygulamayı kilitlemesin.
            pass
    return data


def save_settings(settings: dict) -> None:
    """Ayarları atomik olarak yazar (yarım kalan dosya bırakmaz)."""
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(settings, ensure_ascii=False, indent=2)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=".config-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            try:
                os.unlink(tmp)
            except OSError:
                pass


def secret_status(settings: dict) -> dict[str, bool]:
    """Hangi API anahtarının girilmiş olduğunu döndürür (arayüzde ✓ göstermek için)."""
    return {
        "cloudflare": bool(settings.get("cloudflare_account_id") and settings.get("cloudflare_api_token")),
        "gemini": bool(settings.get("gemini_api_key")),
    }
