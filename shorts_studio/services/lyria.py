"""Lyria RealTime — deneysel, opsiyonel yapay zekâ müziği.

Durum (Google dokümanı, 2026): Lyria RealTime **WebSocket** üzerinden çalışır
(``wss://…/ws/google.ai.generativelanguage.v1alpha.GenerativeService.BidiGenerateMusic``),
model kimliği ``models/lyria-realtime-exp``, çıktı **48 kHz stereo 16-bit PCM**.
Python SDK'sı ``google-genai`` (``client.aio.live.music.connect``) üzerinden
kullanılır; SDK isteğe bağlıdır (``pip install google-genai``).

Bu modül SDK yoksa / ağ yoksa / erişim yoksa **anlaşılır Türkçe hata** verir;
çağıran taraf (arayüz) otomatik olarak yerleşik üreticiye düşer.

Notlar:
  * Ücretsiz katmanda kullanılabilirliği **garanti değildir** (deneysel model).
  * Çıktı enstrümantaldir (sözsüz), SynthID ile filigranlanır.
  * Ek API anahtarı GEREKMEZ: mevcut Gemini anahtarı kullanılır.
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass

MODEL_NAME = "models/lyria-realtime-exp"
API_VERSION = "v1alpha"
SAMPLE_RATE = 48000
CHANNELS = 2
DEFAULT_PROMPTS = (
    "sufi ney, ambient, meditative, instrumental, no vocals, slow, reverb",
)


class LyriaError(RuntimeError):
    """Lyria kullanılamıyor; arayüz yerleşik üreticiye düşer."""

    def __init__(self, message: str, *, kind: str = "error"):
        super().__init__(message)
        self.kind = kind


@dataclass
class LyriaResult:
    audio: "object"            # numpy (n, 2) float32
    sample_rate: int
    prompt: str = ""
    duration: float = 0.0


def sdk_available() -> bool:
    """``google-genai`` kurulu mu?"""
    try:
        __import__("google.genai")
    except Exception:  # noqa: BLE001
        return False
    return True


def availability_note() -> str:
    if not sdk_available():
        return ("Lyria için “google-genai” paketi gerekli (pip install google-genai). "
                "Kurulmadan yerleşik üretici kullanılabilir.")
    return ("Lyria RealTime deneysel bir modeldir; ücretsiz katmanda erişim garanti "
            "değildir. Erişim yoksa yerleşik üreticiye düşülür.")


def generate(prompt: str, duration_sec: float, *, api_key: str,
             bpm: int = 55, guidance: float = 4.0, density: float = 0.35,
             brightness: float = 0.4, timeout: float = 20.0) -> LyriaResult:
    """İstenen süre kadar PCM toplar; (n,2) float32 döndürür.

    Bloke eden çağrı: işçi iş parçacığında kullanılır (kendi event loop'u).
    """
    if not (api_key or "").strip():
        raise LyriaError("Lyria için Gemini API anahtarı gerekli (Ayarlar → API Anahtarları).",
                         kind="auth")
    if duration_sec <= 0:
        raise LyriaError("Süre 0'dan büyük olmalı.")
    try:
        import numpy as np
        from google import genai
        from google.genai import types
    except Exception as exc:  # noqa: BLE001
        raise LyriaError(
            "Lyria kullanılamıyor: “google-genai” paketi bulunamadı. "
            "Yerleşik üretici ile devam edebilirsiniz.",
            kind="sdk") from exc

    text = (prompt or "").strip() or DEFAULT_PROMPTS[0]
    target = float(duration_sec)
    chunks: list[bytes] = []

    async def _collect() -> None:
        client = genai.Client(api_key=api_key,
                              http_options={"api_version": API_VERSION})
        start = time.monotonic()
        async with client.aio.live.music.connect(model=MODEL_NAME) as session:
            await session.set_weighted_prompts(
                prompts=[types.WeightedPrompt(text=text, weight=1.0)])
            config_kwargs = {"bpm": int(max(60, min(200, bpm))),
                             "density": float(max(0.0, min(1.0, density))),
                             "brightness": float(max(0.0, min(1.0, brightness))),
                             "guidance": float(max(0.0, min(6.0, guidance)))}
            try:
                await session.set_music_generation_config(
                    config=types.LiveMusicGenerationConfig(**config_kwargs))
            except TypeError:
                # SDK alan adları değişirse yalnızca bpm ile devam et
                await session.set_music_generation_config(
                    config=types.LiveMusicGenerationConfig(bpm=config_kwargs["bpm"]))
            await session.play()

            async def _receive() -> None:
                async for message in session.receive():
                    server = getattr(message, "server_content", None)
                    audio_chunks = getattr(server, "audio_chunks", None) if server else None
                    if not audio_chunks:
                        continue
                    if not isinstance(audio_chunks, (list, tuple)):
                        audio_chunks = [audio_chunks]
                    for chunk in audio_chunks:
                        data = getattr(chunk, "data", None)
                        if data:
                            chunks.append(data)
                    collected = sum(len(c) for c in chunks)
                    if collected >= target * SAMPLE_RATE * CHANNELS * 2 * 1.02:
                        return

            receiver = asyncio.create_task(_receive())
            try:
                while not receiver.done():
                    await asyncio.sleep(0.1)
                    if time.monotonic() - start > target + timeout:
                        break
            finally:
                receiver.cancel()
                try:
                    await receiver
                except (asyncio.CancelledError, Exception):  # noqa: BLE001
                    pass
                try:
                    await session.stop()
                except Exception:  # noqa: BLE001
                    pass

    try:
        asyncio.run(_collect())
    except LyriaError:
        raise
    except Exception as exc:  # noqa: BLE001 - SDK/ağ hataları çok çeşitli
        name = type(exc).__name__
        text_lower = str(exc).lower()
        if "quota" in text_lower or "429" in text_lower or "resource_exhausted" in text_lower:
            raise LyriaError(
                "Lyria: ücretsiz kota/limit doldu (429). Yerleşik üretici ile devam edin.",
                kind="quota") from exc
        if "permission" in text_lower or "403" in text_lower or "not found" in text_lower \
                or "404" in text_lower or "unsupported" in text_lower:
            raise LyriaError(
                "Lyria bu anahtar/hesap için açık değil (deneysel model). "
                "Yerleşik üretici kullanılabilir.", kind="unavailable") from exc
        if "api key" in text_lower or "unauthenticated" in text_lower or "401" in text_lower:
            raise LyriaError("Lyria: API anahtarı geçersiz (401).", kind="auth") from exc
        if "connect" in text_lower or "network" in text_lower or "timeout" in text_lower \
                or "getaddrinfo" in text_lower:
            raise LyriaError(
                "Lyria'ya bağlanılamadı (internet/erişim yok). Yerleşik üretici ile devam edin.",
                kind="network") from exc
        raise LyriaError(f"Lyria hatası ({name}): {exc}", kind="error") from exc

    if not chunks:
        raise LyriaError("Lyria ses üretmedi (boş yanıt). Yerleşik üretici ile deneyin.",
                         kind="empty")
    raw = b"".join(chunks)
    pcm = np.frombuffer(raw[: (len(raw) // 4) * 4], dtype="<i2").astype(np.float32) / 32768.0
    frames = pcm.size // CHANNELS
    audio = pcm[: frames * CHANNELS].reshape(-1, CHANNELS)
    wanted = int(round(target * SAMPLE_RATE))
    if audio.shape[0] < wanted:
        # az gelen veriyi başa sararak değil, sessizlikle tamamla (arabirim tarafı
        # yerleşik üreticiye düşme kararı verebilir; burada tolerans gösteriyoruz)
        if audio.shape[0] < wanted * 0.5:
            raise LyriaError(
                f"Lyria yeterli ses üretmedi ({audio.shape[0] / SAMPLE_RATE:.1f} sn / "
                f"{target:.1f} sn). Yerleşik üretici ile deneyin.", kind="short")
        pad = wanted - audio.shape[0]
        audio = np.concatenate([audio, np.zeros((pad, CHANNELS), np.float32)], axis=0)
    audio = audio[:wanted]
    peak = float(np.max(np.abs(audio))) or 1.0
    if peak > 0.89:
        audio = audio * (0.89 / peak)
    return LyriaResult(audio=audio.astype(np.float32), sample_rate=SAMPLE_RATE,
                       prompt=text, duration=audio.shape[0] / SAMPLE_RATE)
