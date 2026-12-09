"""Donanıma bağlı performans bütçeleri.

Kare/gecikme bütçeleri **geliştirici makinesinde** ölçülen değerlerdir. CI
koşucuları GPU'suz ve paylaşımlı olduğu için aynı iş 2–3 kat sürebilir; bu
yüzden CI'da tanımlı bir tolerans uygulanır (davranış değişmez, yalnızca
eşik gevşer). Ölçülen yerel değerler NOTES.md'de kayıtlıdır.
"""
from __future__ import annotations

import os

#: CI'da bütçe çarpanı (paylaşımlı, GPU'suz koşucu)
CI_FACTOR = 2.5


def on_ci() -> bool:
    return bool(os.environ.get("CI") or os.environ.get("GITHUB_ACTIONS"))


def budget(ms: float) -> float:
    """Bütçeyi ortama göre döndür (CI'da gevşetilmiş)."""
    return ms * CI_FACTOR if on_ci() else ms
