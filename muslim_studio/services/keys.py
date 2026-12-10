"""Birden fazla Gemini API anahtarı: liste, sıra, durum, otomatik döndürme.

Motivasyon
----------
Ücretsiz Gemini kotası anahtar başına günlük sınırlıdır. Kullanıcı birden çok
anahtar girip (kendi hesapları) kotası dolan anahtar **soğumaya** alınırken
sıradakine geçilmesini ister. Anahtarlar **yalnızca yerelde** tutulur ve
arayüzde maskelenir.

Tasarım
-------
* ``config.json`` içinde ``gemini_api_keys``: ``[{"key", "label", "status",
  "cooldown_until", "note", "checked"}]`` — sıra listenin sırasıdır.
* Eski tek anahtar (``gemini_api_key``) ilk açılışta **otomatik** taşınır;
  hiçbir anahtar kaybolmaz (eski alan da korunur).
* Durumlar: ``ok`` (çalışıyor), ``quota`` (kota doldu), ``invalid`` (geçersiz),
  ``unknown`` (henüz denenmedi).
* ``KeyRotator`` sırayla dener; 429/kota/limit-0 → anahtarı soğumaya alır ve
  sıradakine geçer. Hepsi tükenirse tek, anlaşılır bir hata verir.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field

#: Durum etiketleri (arayüzde gösterilir)
STATUS_LABELS = {
    "ok": "çalışıyor",
    "quota": "kota doldu",
    "invalid": "geçersiz",
    "unknown": "denenmedi",
}

#: Kota türüne göre soğuma süresi (saniye)
COOLDOWN_ZERO = 60 * 60 * 6          # limit 0 → model anahtara kapalı: uzun
COOLDOWN_DAILY = 60 * 60 * 6         # günlük kota
COOLDOWN_RATE = 60 * 2               # dakika/saniye sınırı: kısa
COOLDOWN_DEFAULT = 60 * 10


def mask(key: str) -> str:
    """``AIzaSyAbc…xyz9`` biçiminde maskeler (tam anahtar hiç gösterilmez)."""
    key = (key or "").strip()
    if not key:
        return ""
    if len(key) <= 10:
        return key[:2] + "…" + key[-2:]
    return f"{key[:6]}…{key[-4:]}"


def cooldown_for(quota_kind: str) -> float:
    return {
        "zero_limit": COOLDOWN_ZERO,
        "daily": COOLDOWN_DAILY,
        "rate": COOLDOWN_RATE,
        "quota": COOLDOWN_DEFAULT,
    }.get(quota_kind or "", COOLDOWN_DEFAULT)


@dataclass
class ApiKey:
    key: str = ""
    label: str = ""
    status: str = "unknown"          # ok | quota | invalid | unknown
    cooldown_until: float = 0.0      # unix zaman
    note: str = ""
    checked: float = 0.0

    def to_dict(self) -> dict:
        return {"key": self.key, "label": self.label, "status": self.status,
                "cooldown_until": float(self.cooldown_until), "note": self.note,
                "checked": float(self.checked)}

    @classmethod
    def from_dict(cls, data: object) -> "ApiKey":
        if isinstance(data, str):            # çok eski biçim: düz anahtar listesi
            return cls(key=data.strip())
        if not isinstance(data, dict):
            return cls()
        status = str(data.get("status") or "unknown")
        return cls(
            key=str(data.get("key") or "").strip(),
            label=str(data.get("label") or ""),
            status=status if status in STATUS_LABELS else "unknown",
            cooldown_until=float(data.get("cooldown_until") or 0.0),
            note=str(data.get("note") or ""),
            checked=float(data.get("checked") or 0.0),
        )

    # ---------------------------------------------------------------- #
    def available(self, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        return bool(self.key) and self.cooldown_until <= now

    def status_label(self) -> str:
        if self.status == "unknown" and self.key:
            return STATUS_LABELS["unknown"]
        return STATUS_LABELS.get(self.status, self.status)

    def display(self) -> str:
        name = self.label.strip() or mask(self.key)
        return f"{name} · {mask(self.key)} · {self.status_label()}"


# --------------------------------------------------------------------------- #
# Ayar (config) tarafı
# --------------------------------------------------------------------------- #
def load_keys(settings: dict) -> list[ApiKey]:
    """Ayardan anahtar listesini okur; eski tek anahtarı taşır (kayıp yok)."""
    raw = settings.get("gemini_api_keys")
    keys: list[ApiKey] = []
    if isinstance(raw, list):
        for item in raw:
            entry = ApiKey.from_dict(item)
            if entry.key:
                keys.append(entry)
    legacy = str(settings.get("gemini_api_key") or "").strip()
    if legacy and not any(k.key == legacy for k in keys):
        keys.insert(0, ApiKey(key=legacy, label="Eski anahtar", status="unknown"))
    # Yinelenenleri at (ilk görülen kalır)
    seen: set[str] = set()
    unique: list[ApiKey] = []
    for entry in keys:
        if entry.key in seen:
            continue
        seen.add(entry.key)
        unique.append(entry)
    return unique


def save_keys(settings: dict, keys: list[ApiKey]) -> None:
    """Listeyi ayara yazar (eski alanı da güncel tutar)."""
    settings["gemini_api_keys"] = [k.to_dict() for k in keys]
    first = next((k for k in keys if k.key), None)
    settings["gemini_api_key"] = first.key if first else ""


def apply_status(keys: list[ApiKey], key: str, status: str, *,
                 quota_kind: str = "", note: str = "",
                 now: float | None = None) -> list[ApiKey]:
    """Belirli bir anahtarın durumunu günceller (soğuma dahil)."""
    now = time.time() if now is None else now
    for entry in keys:
        if entry.key != key:
            continue
        entry.status = status
        entry.checked = now
        entry.note = note[:300]
        if status == "quota":
            entry.cooldown_until = now + cooldown_for(quota_kind)
        elif status == "ok":
            entry.cooldown_until = 0.0
        elif status == "invalid":
            entry.cooldown_until = now + COOLDOWN_ZERO
    return keys


def active_key(keys: list[ApiKey], now: float | None = None) -> ApiKey | None:
    """Sıradaki kullanılabilir anahtar (soğumada olmayan ilk)."""
    for entry in keys:
        if entry.available(now):
            return entry
    return None


def move(keys: list[ApiKey], index: int, delta: int) -> list[ApiKey]:
    """Listede yukarı/aşağı taşır (sıra = öncelik)."""
    target = index + delta
    if 0 <= index < len(keys) and 0 <= target < len(keys):
        keys[index], keys[target] = keys[target], keys[index]
    return keys


# --------------------------------------------------------------------------- #
# Döndürücü
# --------------------------------------------------------------------------- #
@dataclass
class RotationOutcome:
    """Bir çağrı denemesinin sonucu."""

    ok: bool = False
    value: object = None
    key: str = ""
    error: str = ""
    tried: list = field(default_factory=list)
    exhausted: bool = False
    #: Denenen anahtarların hata sınıfı (``auth`` / ``quota`` / ``network`` …)
    kinds: list = field(default_factory=list)
    #: Denenen anahtarlardan gelen hata metinleri (teknik ayrıntı)
    errors: list = field(default_factory=list)


class KeyRotator:
    """Anahtarları sırayla dener; kotayı soğumaya alır.

    ``attempt(key)`` çağrılabilir bir nesne alır:

    * Başarılıysa değer döner.
    * ``QuotaLike`` (``kind == "quota"`` veya ``zero_limit``) atarsa anahtar
      soğumaya alınır, sıradaki denenir.
    * ``AuthLike`` (``kind == "auth"``) atarsa anahtar geçersiz işaretlenir.
    * Diğer hatalar (ağ vb.) **hemen** yukarı fırlatılır: anahtar suçlu değildir.
    """

    def __init__(self, keys: list[ApiKey], *, on_change=None):
        self.keys = keys
        self.on_change = on_change
        #: Anahtarlar oku/yaz sırasında okunuyor mu? (testler ve salt-okunur profiller)
        self.persist = True

    # ------------------------------------------------------------------ #
    def ordered(self, now: float | None = None) -> list[ApiKey]:
        return [k for k in self.keys if k.available(now)]

    def run(self, attempt) -> RotationOutcome:
        outcome = RotationOutcome()
        candidates = self.ordered()
        if not candidates:
            outcome.exhausted = True
            outcome.error = self.exhausted_message()
            return outcome
        for entry in candidates:
            outcome.tried.append(entry.key)
            try:
                outcome.value = attempt(entry.key)
                apply_status(self.keys, entry.key, "ok")
                outcome.ok = True
                outcome.key = entry.key
                self._notify()
                return outcome
            except Exception as exc:            # noqa: BLE001 - sınıflandırılır
                kind = getattr(exc, "kind", "") or ""
                outcome.kinds.append(kind or "other")
                #: Kullanıcıya gösterilecek ayrıntılar (ham sunucu metinleri)
                outcome.errors.append(str(exc))
                quota_kind = getattr(exc, "quota_kind", "") or (
                    "zero_limit" if getattr(exc, "zero_limit", False) else "")
                message = str(exc)
                if kind == "quota" or getattr(exc, "zero_limit", False):
                    apply_status(self.keys, entry.key, "quota",
                                 quota_kind=quota_kind or "quota", note=message)
                    outcome.error = message
                    self._notify()
                    continue
                if kind == "auth":
                    apply_status(self.keys, entry.key, "invalid", note=message)
                    outcome.error = message
                    self._notify()
                    continue
                # Ağ/sunucu: anahtarı suçlama, hemen bildir
                outcome.error = message
                outcome.exhausted = False
                raise
        outcome.exhausted = True
        outcome.error = self.exhausted_message()
        return outcome

    def exhausted_message(self) -> str:
        cooling = [k for k in self.keys if k.key]
        lines = ["Tüm Gemini API anahtarları tükendi (kota/geçersiz) → seslendirme yapılmadı."
                 if cooling else
                 "Gemini API anahtarı girilmemiş → seslendirme yapılmadı."]
        for entry in cooling:
            lines.append(f"• {mask(entry.key)}: {entry.status_label()}")
        lines.append("Ayarlar → API Anahtarları bölümünde yeni anahtar ekleyebilir veya "
                     "durumları test edebilirsiniz.")
        return "\n".join(lines)

    def _notify(self) -> None:
        if not self.persist:
            return
        if callable(self.on_change):
            try:
                self.on_change(self.keys)
            except Exception:                   # noqa: BLE001 - bildirim isteğe bağlı
                pass


__all__ = [
    "ApiKey", "STATUS_LABELS", "load_keys", "save_keys", "apply_status",
    "active_key", "move", "mask", "cooldown_for", "KeyRotator", "RotationOutcome",
]


# --------------------------------------------------------------------------- #
# Toplu ekleme (çok satırlı kutu)
# --------------------------------------------------------------------------- #
#: Bir anahtarın kabul edilmesi için gereken en kısa uzunluk.
MIN_KEY_LENGTH = 20


@dataclass
class BulkResult:
    """Toplu ekleme özeti: eklendi / tekrar / geçersiz."""

    added: list[ApiKey] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    invalid: list[tuple[str, str]] = field(default_factory=list)   # (kırpılmış, sebep)

    @property
    def summary(self) -> str:
        return (f"{len(self.added)} eklendi, {len(self.duplicates)} tekrar, "
                f"{len(self.invalid)} geçersiz")

    def invalid_note(self) -> str:
        """Geçersizlerin **maskeli** listesi (tam anahtar gösterilmez)."""
        if not self.invalid:
            return ""
        parts = [f"{mask(key) or '(boş)'} ({reason})" for key, reason in self.invalid]
        return "Geçersiz: " + ", ".join(parts)


def split_keys(text: str) -> list[str]:
    """Metni anahtarlara böler: satır sonu, virgül, noktalı virgül, boşluk.

    Boş parçalar atılır. Sıra korunur (öncelik = yazılma sırası).
    """
    import re

    return [piece for piece in re.split(r"[\s,;]+", text or "") if piece]


def next_label(index: int) -> str:
    """``Anahtar 1``, ``Anahtar 2`` … (var olanlardan sonra devam eder)."""
    return f"Anahtar {index}"


def add_bulk(text: str, existing: list[ApiKey]) -> BulkResult:
    """Çok satırlı metinden anahtarları **sırayla** ekler.

    * Bölme: satır sonu / virgül / noktalı virgül / boşluk.
    * Kırpma, boşları atma, listeye **ve** kendi içinde tekrarları atma.
    * 20 karakterden kısa veya **boşluk içeren** parçalar geçersiz sayılır
      (boşluk kuralı bölme yüzünden pratikte tetiklenmez; yine de savunmalı).
    * Ön ek kısıtı yok: ``AIza…`` olmayan anahtarlar da kabul edilir.
    """
    result = BulkResult()
    seen = {entry.key for entry in existing if entry.key}
    start = len(existing) + 1
    for piece in split_keys(text):
        key = piece.strip()
        if not key:
            continue
        if key in seen:
            # Listede ya da bu yapıştırmada daha önce görüldü → tekrar.
            result.duplicates.append(key)
            continue
        reason = ""
        if len(key) < MIN_KEY_LENGTH:
            reason = f"{MIN_KEY_LENGTH} karakterden kısa"
        elif any(ch.isspace() for ch in key):
            reason = "boşluk içeriyor"
        if reason:
            result.invalid.append((key, reason))
            continue
        entry = ApiKey(key=key, label=next_label(start + len(result.added)))
        result.added.append(entry)
        seen.add(key)
    return result
