"""Müzik arama kalitesi (v1.3.1): eleme + süre + alaka sıralaması.

Kullanıcı isteği:
* Başlık/etiket/açıklamada ezan, konuşma, ders, kıraat, vokal, ilahi, ses
  efekti, zamanlayıcı geçen sonuçlar **elenir**.
* Süresi 30 sn altı ya da **bilinmeyen (0:00)** sonuçlar elenir; 30 sn–15 dk
  tercih edilir; kısa dosyalar döngüyle uzatılır.
* Sorgu önceliği: ney, sufi, ambient, meditation, oud, handpan, drone,
  "middle eastern instrumental", "spiritual instrumental".
* Lisans süzgeci korunur: CC0/PD/CC-BY; NC/ND asla.
"""
from __future__ import annotations

import pytest

from muslim_studio.services import music_search as ms
from muslim_studio.services.music_search import AudioResult


def make(title: str, duration: float = 120.0, license: str = "cc0",
         genres: list | None = None) -> AudioResult:
    return AudioResult(source="openverse", id=title, title=title, artist="a",
                       duration=duration, license=license, genres=genres or [],
                       audio_url="https://example.test/x.mp3")


# --------------------------------------------------------------------------- #
# Eleme listesi
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("title", [
    "Call to prayer", "Adhan at dawn", "Ezan", "AZAN makam", "Salah call",
    "Imam speaking", "Speech about patience", "Talk on mercy", "Lecture 3",
    "Sermon part 1", "Interview with sheikh", "Podcast episode",
    "Quran recitation", "Quraan surah", "Dua for morning",
    "Vocal improvisation", "Voice only", "Singing nasheed", "Nasheed",
    "SFX wind", "Sound effect bell", "Timer beep", "Alarm clock",
])
def test_radio_and_talk_results_are_excluded(title):
    assert ms.is_excluded(title), title
    assert not ms.looks_instrumental(title)


@pytest.mark.parametrize("title", [
    "Ney improvisation", "Sufi ambient", "Oud taqsim", "Handpan meditation",
    "Drone in D", "Middle eastern instrumental", "Spiritual instrumental",
    "Ambient pad loop",
])
def test_instrumental_results_are_kept(title):
    assert not ms.is_excluded(title), title
    assert ms.looks_instrumental(title)


def test_exclusion_checks_tags_and_description_too():
    assert ms.is_excluded("Track 01", ["adhan"], "")
    assert ms.is_excluded("Track 02", [], "recorded live call to prayer")
    assert not ms.is_excluded("Track 03", ["ney", "sufi"], "instrumental")


def test_word_boundaries_prevent_false_positives():
    # "talks" gibi çekimler yakalanır; "talking drum" da konuşma sayılır (güvenli).
    assert ms.is_excluded("Talks about life")
    # Ama "voiceless" gibi bir kelime "voice" ile eşleşmemeli (kelime sınırı).
    assert not ms.is_excluded("Voiceless ambient")


def test_hyphenated_terms_are_normalized():
    assert ms.is_excluded("sound-effect pack")
    assert ms.is_excluded("call-to-prayer")


# --------------------------------------------------------------------------- #
# Süre süzgeci
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("duration,ok", [
    (0.0, False), (0.5, False), (29.9, False), (30.0, True), (90.0, True),
    (15 * 60.0, True), (20 * 60.0, True),
])
def test_duration_gate(duration, ok):
    assert ms.duration_ok(duration) is ok


def test_unknown_duration_is_rejected():
    """Süresi bilinmeyen (0:00) sonuç kabul edilmez."""
    assert not ms.duration_ok(0.0)


def test_parse_openverse_drops_short_and_unknown_durations():
    payload = {"results": [
        {"id": "1", "title": "Ney loop", "license": "cc0", "url": "https://x/1.mp3",
         "duration": 3000},                                    # 3 sn → elenir
        {"id": "2", "title": "Ney long", "license": "cc0", "url": "https://x/2.mp3",
         "duration": None},                                    # bilinmiyor → elenir
        {"id": "3", "title": "Ney real", "license": "cc0", "url": "https://x/3.mp3",
         "duration": 120000},                                  # 120 sn → kalır
    ]}
    kept = ms.parse_openverse(payload)
    assert [item.id for item in kept] == ["3"]


def test_parse_openverse_drops_radio_and_talk():
    payload = {"results": [
        {"id": "1", "title": "Adhan", "license": "cc0", "url": "https://x/1.mp3",
         "duration": 200},
        {"id": "2", "title": "Sermon", "tags": ["lecture"], "license": "cc0",
         "url": "https://x/2.mp3", "duration": 200},
        {"id": "3", "title": "Oud taqsim", "license": "cc0", "url": "https://x/3.mp3",
         "duration": 200},
    ]}
    kept = ms.parse_openverse(payload)
    assert [item.id for item in kept] == ["3"]


def test_parse_openverse_keeps_license_filter():
    payload = {"results": [
        {"id": "nc", "title": "Ney", "license": "by-nc", "url": "https://x/a.mp3",
         "duration": 200},
        {"id": "nd", "title": "Ney", "license": "by-nd", "url": "https://x/b.mp3",
         "duration": 200},
        {"id": "ok", "title": "Ney", "license": "by", "url": "https://x/c.mp3",
         "duration": 200},
    ]}
    kept = ms.parse_openverse(payload)
    assert [item.id for item in kept] == ["ok"]


# --------------------------------------------------------------------------- #
# Sorgu önceliği
# --------------------------------------------------------------------------- #
def test_default_query_priority():
    assert ms.DEFAULT_QUERIES[:5] == ("ney", "sufi", "ambient", "meditation", "oud")
    assert "handpan" in ms.DEFAULT_QUERIES
    assert "drone" in ms.DEFAULT_QUERIES
    assert "middle eastern instrumental" in ms.DEFAULT_QUERIES
    assert "spiritual instrumental" in ms.DEFAULT_QUERIES


# --------------------------------------------------------------------------- #
# Sıralama: alaka + süre
# --------------------------------------------------------------------------- #
def test_ranking_prefers_relevant_then_good_duration():
    results = [
        make("Ambient pad", 60.0, "cc0"),          # alakasız başlık
        make("Ney improvisation", 600.0, "cc0"),   # alakalı, uzun
        make("Ney short loop", 40.0, "cc0"),       # alakalı, döngüye uygun
    ]
    ranked = ms.rank_results(results, "ney")
    assert ranked[0].title.startswith("Ney")
    assert ranked[-1].title == "Ambient pad"


def test_ranking_puts_cc0_before_cc_by():
    results = [make("Ney by", 120.0, "by"), make("Ney cc0", 120.0, "cc0")]
    ranked = ms.rank_results(results, "ney")
    assert ranked[0].license == "cc0"


def test_duration_score_prefers_loop_length():
    assert ms.duration_score(90.0) > ms.duration_score(15 * 60.0)
    assert ms.duration_score(30.0) > ms.duration_score(0.0)
    assert ms.duration_score(20 * 60.0) < ms.duration_score(60.0)


def test_relevance_score_counts_query_words():
    ney = make("Ney taksim", 100.0, genres=["ney", "sufi"])
    other = make("Rock beat", 100.0, genres=["rock"])
    assert ms.relevance_score(ney, "ney") > ms.relevance_score(other, "ney")


def test_search_all_returns_ranked_and_filtered(monkeypatch):
    """``search_all`` eleme + sıralamayı uygular (ağ sahte)."""
    rows = [
        ms.AudioResult(source="o", id="1", title="Adhan", duration=200, license="cc0",
                       audio_url="https://x/1.mp3"),
        ms.AudioResult(source="o", id="2", title="Ney loop", duration=45, license="cc0",
                       audio_url="https://x/2.mp3"),
        ms.AudioResult(source="o", id="3", title="Ney ultra", duration=900, license="by",
                       audio_url="https://x/3.mp3"),
    ]
    monkeypatch.setattr(ms, "search_openverse",
                        lambda query, **kw: list(rows) if query == "ney" else [])
    results, warnings = ms.search_all(queries=("ney",), per_query=10)
    assert [item.id for item in results] == ["2", "3"]      # Adhan elendi
    assert not warnings
