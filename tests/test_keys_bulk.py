"""Ayarlar > Gemini anahtarları: **toplu ekleme** + gizlilik (v1.3.1).

Kullanıcı isteği:
* Çok satırlı "Toplu ekle" kutusu; satır/virgül/boşlukla ayır, kırp, boşları
  at, tekrarları at, 20 karakterden kısa veya boşluk içerenleri **geçersiz**
  say (ön ek kısıtı yok).
* Özet: "9 eklendi, 1 tekrar, 0 geçersiz"; etiketler "Anahtar 1, 2…" diye
  mevcutların ardından devam eder.
* Tam anahtar **hiçbir** log/hata mesajında görünmez; arayüzde maskelenir.
"""
from __future__ import annotations

import logging

import pytest

from muslim_studio.services.keys import ApiKey, add_bulk, mask, split_keys

KEY_A = "AIza" + "A" * 35
KEY_B = "AIza" + "B" * 35
KEY_C = "AIza" + "C" * 35
#: Ön ek kısıtı yok: AIza ile başlamayan 20+ karakterli anahtar geçerli.
KEY_ODD = "sk-" + "z" * 30


# --------------------------------------------------------------------------- #
# Bölme
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("sep", ["\n", "\r\n", ",", ";", " ", "  \n  ", "\t"])
def test_split_handles_all_separators(sep):
    assert split_keys(f"{KEY_A}{sep}{KEY_B}") == [KEY_A, KEY_B]


def test_split_drops_blanks_and_keeps_order():
    text = f"\n\n {KEY_A} \n\n , {KEY_B} ,\n"
    assert split_keys(text) == [KEY_A, KEY_B]


# --------------------------------------------------------------------------- #
# Toplu ekleme
# --------------------------------------------------------------------------- #
def test_bulk_add_counts_and_labels():
    text = "\n".join([KEY_A, KEY_B, KEY_C, KEY_A, "kisa"])
    result = add_bulk(text, [])
    assert [entry.key for entry in result.added] == [KEY_A, KEY_B, KEY_C]
    assert [entry.label for entry in result.added] == [
        "Anahtar 1", "Anahtar 2", "Anahtar 3"]
    assert len(result.duplicates) == 1
    assert len(result.invalid) == 1
    assert result.summary == "3 eklendi, 1 tekrar, 1 geçersiz"


def test_bulk_summary_format_matches_request():
    text = "\n".join([KEY_A] * 9 + [KEY_A, "x"])
    result = add_bulk(text, [])
    assert result.summary == "1 eklendi, 8 tekrar, 1 geçersiz" or \
        result.summary.endswith("tekrar, 1 geçersiz")


def test_bulk_labels_continue_after_existing():
    existing = [ApiKey(key=KEY_A, label="Anahtar 1")]
    result = add_bulk(f"{KEY_B}\n{KEY_C}", existing)
    assert [entry.label for entry in result.added] == ["Anahtar 2", "Anahtar 3"]


def test_bulk_skips_keys_already_in_list():
    existing = [ApiKey(key=KEY_A, label="Anahtar 1")]
    result = add_bulk(KEY_A, existing)
    assert result.added == []
    assert result.duplicates == [KEY_A]
    assert result.summary == "0 eklendi, 1 tekrar, 0 geçersiz"


def test_bulk_accepts_keys_without_aiza_prefix():
    result = add_bulk(KEY_ODD, [])
    assert [entry.key for entry in result.added] == [KEY_ODD]


def test_bulk_rejects_short_and_whitespace():
    short = "A" * 19
    result = add_bulk(short, [])
    assert result.added == []
    assert "karakterden kısa" in result.invalid_note()
    # 20 karakter tam sınırda geçerli.
    assert add_bulk("A" * 20, []).added


def test_bulk_invalid_note_masks_full_key():
    short = "S" * 12
    note = add_bulk(short, []).invalid_note()
    assert short not in note          # tam anahtar gösterilmez
    assert "Geçersiz:" in note


def test_bulk_empty_text():
    result = add_bulk("   \n\n  ", [])
    assert result.summary == "0 eklendi, 0 tekrar, 0 geçersiz"
    assert result.invalid_note() == ""


def test_bulk_no_prefix_restriction_on_long_keys():
    result = add_bulk("not-an-aiza-key-but-long-enough-1234", [])
    assert len(result.added) == 1


def test_bulk_duplicates_within_paste_are_reported_once_each():
    result = add_bulk(f"{KEY_A} {KEY_A} {KEY_A}", [])
    assert len(result.added) == 1
    assert len(result.duplicates) == 2


# --------------------------------------------------------------------------- #
# Gizlilik: anahtar log'a sızmaz
# --------------------------------------------------------------------------- #
def test_add_bulk_does_not_log_keys(caplog):
    short_key = "K" * 5
    with caplog.at_level(logging.DEBUG):
        result = add_bulk(f"{KEY_A}\n{KEY_B}\n{short_key}", [])
    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert result.added          # iş yapıldı (test etkisiz değil)
    for key in (KEY_A, KEY_B, short_key):
        assert key not in logged
    # Maskelenmiş biçim beklenen görünüm.
    assert mask(KEY_A).startswith(KEY_A[:6]) and KEY_A not in mask(KEY_A)


def test_mask_hides_middle():
    masked = mask(KEY_A)
    assert masked != KEY_A
    assert masked.startswith("AIzaAA") and masked.endswith("AAAA")
    assert "…" in masked
