"""Shorts Studio — ücretsiz, yerel YouTube Shorts (9:16) video üretici.

Tamamen ücretsiz araçlarla çalışır:
  * Pillow + NumPy + OpenCV  → görüntü işleme
  * imageio-ffmpeg (libx264) → MP4 kodlama
  * PySide6                  → masaüstü arayüz
  * Cloudflare Workers AI    → opsiyonel yapay zekâ arka planı
  * Gemini                   → opsiyonel başlık/açıklama önerisi
  * api.alquran.cloud        → anahtarsız Türkçe meal
"""

APP_NAME = "Shorts Studio"
APP_VERSION = "1.0.0"

__all__ = ["APP_NAME", "APP_VERSION"]
