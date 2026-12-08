"""Müzik ayarları ve makam tanımları.

Makam perdeleri **cent** cinsinden yazılır; 12-TET'e yuvarlanmaz. Türk müziğinde
kullanılan dörtte bir ses (koma) perdeleri böylece korunur. Örneğin Segâh'ın
dik kürdî perdesi karardan 5 koma pesttir (≈ 113 cent), Hicaz'ın dik kürdîsi
≈ 129 cent, Uşşak'ın segâh perdesi ≈ 113+90 = 203... gibi.

Perde adları Arel–Ezgi–Uzdilek sistemiyle: ``K`` = koma (≈ 22.6 cent),
``B`` = bakiye (4 koma ≈ 90 cent), ``T`` = tanini (5 koma ≈ 113 cent).
"""
from __future__ import annotations

from dataclasses import dataclass

#: 1 koma ≈ 22.64 cent (1200 cent / 53)
KOMA = 1200.0 / 53.0

#: Arayüzde **bu sırayla** gösterilir (kullanıcı isteği):
#: Telifsiz müzik bul → Yerleşik üretici → Lyria (deneysel) → Kendi dosyam → Müziksiz
MUSIC_MODES = {
    "search": "Telifsiz müzik bul (Openverse / Freesound)",
    "builtin": "Yerleşik üretici (internetsiz, telifsiz)",
    "ai": "Yapay zekâ — Lyria RealTime (deneysel)",
    "library": "Kendi dosyam / kütüphane",
    "none": "Müzik yok",
}
#: Kaynak seçim sırası (UI)
MODE_ORDER = ("search", "builtin", "ai", "library", "none")

#: Duygu → tempo, yoğunluk, oktav eğilimi
MOODS = {
    "sakin": {"label": "Sakin", "bpm": 52, "density": 0.45, "octave": 0, "brightness": 0.45},
    "huzunlu": {"label": "Hüzünlü", "bpm": 46, "density": 0.35, "octave": -1, "brightness": 0.32},
    "aydinlik": {"label": "Aydınlık", "bpm": 62, "density": 0.6, "octave": 1, "brightness": 0.6},
}


@dataclass(frozen=True)
class Maqam:
    key: str
    name: str
    #: Karar (tonik) perdesinden itibaren cent cinsinden perdeler (0 = karar, 1200 = oktav)
    cents: tuple[float, ...]
    #: Seyir yönü: karara iniş için hedef aralık (yüksek perdelerden karara)
    descends: bool = True
    #: Cümle sonlarında en sık kullanılan "asma kalış" perdeleri (indeks)
    cadence: tuple[int, ...] = ()
    note: str = ""


def _c(*komalar: float) -> tuple[float, ...]:
    """Koma listesini cent'e çevirir."""
    return tuple(round(k * KOMA, 3) for k in komalar)


#: 6 makam — perdeler koma cinsinden (Arel–Ezgi–Uzdilek)
MAQAMS: dict[str, Maqam] = {
    # Hicaz: klasik dizi (cent): 0, 113 (T), 407 (T+B+K), 498 (T+T), 611, 905, 1104
    "hicaz": Maqam(
        "hicaz", "Hicaz",
        cents=(0.0, 113.0, 407.0, 498.0, 611.0, 905.0, 1104.0, 1200.0),
        descends=True, cadence=(4, 3, 6),
        note="Yükselen, hüzünlü-dramatik; karara inişte dik kürdî ile karakteristik.",
    ),
    # Rast: 0, 9K, 17K, 22K, 31K, 40K, 48K, 53K  (Rast beşlisi tam)
    "rast": Maqam(
        "rast", "Rast",
        cents=_c(0, 9, 17, 22, 31, 40, 48, 53),
        descends=True, cadence=(4, 3, 5),
        note="Ağırbaşlı, aydınlık; nevâ (5. perde) üzerinde gezinir.",
    ),
    # Hüseyni: 0, 9K, 13K(dik büselik yerine), 22K, 31K ...
    "huseyni": Maqam(
        "huseyni", "Hüseyni",
        cents=_c(0, 9, 13, 22, 31, 40, 44, 53),
        descends=True, cadence=(3, 4, 6),
        note="Sakin, huzurlu; Hüseyni perdesi (5. derece) çok kullanılır.",
    ),
    # Uşşak: 0, 8K, 13K, 22K, 31K, 40K, 44K, 53K
    "ussak": Maqam(
        "ussak", "Uşşak",
        cents=_c(0, 8, 13, 22, 31, 40, 44, 53),
        descends=True, cadence=(2, 3, 5),
        note="Hüzünlü, içli; segâh ve çargâh perdelerinde asma kalışlar.",
    ),
    # Nihavend: Batı minör dizisine çok yakın ama komasız değil: 0, 9K, 13K, 22K, 31K, 36K, 41K, 53K
    "nihavend": Maqam(
        "nihavend", "Nihavend",
        cents=_c(0, 9, 13, 22, 31, 36, 41, 53),
        descends=True, cadence=(3, 4, 5),
        note="Minör karakterli, romantik; en 'tanıdık' makam.",
    ),
    # Segâh: 0, 5K(dik kürdî), 13K, 22K, 27K, 36K, 44K, 53K
    "segah": Maqam(
        "segah", "Segâh",
        cents=_c(0, 5, 13, 22, 27, 36, 44, 53),
        descends=True, cadence=(1, 3, 4),
        note="Tasavvufî, derin; segâh perdesi (dik kürdî) belirleyici.",
    ),
}

MAQAM_CHOICES = {key: m.name for key, m in MAQAMS.items()}

#: Karar (baz) sesler — varsayılan D (yaklaşık 146.83 Hz)
BASE_NOTES = {
    "D": 146.83,
    "C": 130.81,
    "E": 164.81,
    "F": 174.61,
    "G": 196.00,
    "A": 220.00,
    "Bb": 233.08,
    "Re": 146.83,
    "La": 220.00,
}
BASE_NOTE_LABELS = {
    "D": "D (Re) — varsayılan",
    "C": "C (Do)",
    "E": "E (Mi)",
    "F": "F (Fa)",
    "G": "G (Sol)",
    "A": "A (La)",
    "Bb": "Si bemol",
}
DEFAULT_BASE_NOTE = "D"


@dataclass
class MusicSpec:
    """Bir videonun müzik ayarları (proje JSON'una yazılır)."""

    #: builtin | ai | library | none | search
    mode: str = "builtin"
    # --- yerleşik üretici ---
    maqam: str = "huseyni"
    base_note: str = DEFAULT_BASE_NOTE
    mood: str = "sakin"
    seed: int = 94
    percussion: bool = True
    # --- üretilmiş / seçilmiş dosya ---
    path: str = ""                     # kütüphanedeki dosya (library) veya üretilen wav
    title: str = ""                    # insan-okur ad (sidecar'da kullanılır)
    source: str = ""                   # "Yerleşik üretim (telifsiz)" / "Lyria RealTime" / dosya adı
    # --- karıştırma ---
    volume: float = 0.22               # çok alçak: yazıyı ve atmosferi bastırmasın
    fade_in: float = 1.0
    fade_out: float = 1.5
    loop: bool = True

    def validate(self) -> None:
        if self.mode not in MUSIC_MODES:
            self.mode = "builtin"
        if self.mode == "search" and not self.path:
            # Arama modu seçili ama dosya yok: yerleşik üreticiye düş (sessiz kalma)
            self.mode = "builtin"
        if self.maqam not in MAQAMS:
            self.maqam = "huseyni"
        if self.base_note not in BASE_NOTES:
            self.base_note = DEFAULT_BASE_NOTE
        if self.mood not in MOODS:
            self.mood = "sakin"
        self.seed = int(max(0, min(2 ** 31 - 1, int(self.seed or 0))))
        self.volume = float(max(0.0, min(1.0, float(self.volume))))
        self.fade_in = float(max(0.0, min(5.0, float(self.fade_in))))
        self.fade_out = float(max(0.0, min(5.0, float(self.fade_out))))

    # ------------------------------------------------------------------ #
    def describe(self) -> str:
        """Sidecar (.txt) için tek satırlık kaynak açıklaması."""
        if self.mode == "none":
            return "yok"
        if self.mode == "builtin":
            maqam = MAQAMS.get(self.maqam)
            return (f"yerleşik üretim (telifsiz) — {maqam.name if maqam else self.maqam}"
                    f", seed {self.seed}")
        if self.mode == "ai":
            return "Lyria RealTime (yapay zekâ, deneysel)"
        if self.mode == "library":
            return self.title or (self.path.rsplit("/", 1)[-1] if self.path else "dosya")
        if self.mode == "search":
            return f"{self.title or 'telifsiz müzik'} (telifsiz arama)"
        return self.mode

    @property
    def has_music(self) -> bool:
        return self.mode != "none"


def maqam_of(spec: MusicSpec) -> Maqam:
    return MAQAMS.get(spec.maqam, MAQAMS["huseyni"])


def base_frequency(spec: MusicSpec) -> float:
    return BASE_NOTES.get(spec.base_note, BASE_NOTES[DEFAULT_BASE_NOTE])


def mood_of(spec: MusicSpec) -> dict:
    return MOODS.get(spec.mood, MOODS["sakin"])
