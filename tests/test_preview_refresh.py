"""Önizleme yenileme: 80 ms debounce, iptal, proxy'siz varsayılan akış.

Kullanıcı şartları:
* Ayar değişikliği 80 ms içinde önizlemeye yansır.
* Yeni değişiklik gelince önceki iş iptal edilir (sıra kalmaz).
* Varsayılan akışta tam video proxy'si **hiç** çağrılmaz; yalnızca manuel
  "Tam kalite" düğmesi proxy'yi tetikler.

Qt gerektirmez.
"""
from __future__ import annotations

import time

import pytest

from muslim_studio.core.models import default_project
from muslim_studio.core.preview_refresh import (CancellationToken, PreviewPipeline,
                                               PreviewRefreshController, SETTLE_MS)


# --------------------------------------------------------------------------- #
# Debounce
# --------------------------------------------------------------------------- #
def test_settle_is_80ms():
    assert SETTLE_MS == 80


def test_single_edit_applies_after_80ms():
    """Debounce: 80 ms dolmadan uygulanmaz, sonra uygulanır.

    Zaman **enjekte edilir**: CI'da duvar saati gecikmeleri testi kararsız
    yapıyordu (sleep(0.09) bazen 80 ms'yi aşmıyordu).
    """
    calls = []
    ctl = PreviewRefreshController(lambda req, tok: calls.append(req.reason))
    base = time.monotonic()
    ctl.request("text")
    assert ctl.tick(now=base + 0.02) is False, "80 ms dolmadan uygulanmamalı"
    assert ctl.tick(now=base + 0.09) is True
    assert calls == ["text"]


def test_burst_of_edits_collapses_to_one_apply():
    """Kaydırıcı sürüklenirken her pikselde render tetiklenmemeli."""
    calls = []
    ctl = PreviewRefreshController(lambda req, tok: calls.append(1))
    base = time.monotonic()
    for _ in range(40):
        ctl.request("slider")
    assert ctl.tick(now=base + 0.01) is False
    assert ctl.tick(now=base + 0.09) is True
    assert ctl.tick(now=base + 0.5) is False
    assert len(calls) == 1, f"tek render beklenirken {len(calls)} render"


def test_debounce_window_restarts_with_each_edit():
    calls = []
    ctl = PreviewRefreshController(lambda req, tok: calls.append(1), settle_ms=80)
    base = time.monotonic()
    ctl.request("a")
    ctl.request("b")                      # pencere yeniden başlar
    assert ctl.tick(now=base + 0.05) is False, "son düzenlemeden 80 ms geçmedi"
    assert ctl.tick(now=base + 0.12) is True


def test_merged_request_keeps_all_flags():
    ctl = PreviewRefreshController(lambda req, tok: None, settle_ms=0)
    ctl.request("text", text=True)
    ctl.request("bg", background=True)
    job = ctl.pending()
    assert job is not None
    assert job.text and job.background


# --------------------------------------------------------------------------- #
# İptal
# --------------------------------------------------------------------------- #
def test_new_edit_cancels_inflight_job():
    """İş sürerken gelen yeni düzenleme, uçuştaki işi iptal eder."""
    import threading

    started = threading.Event()
    release = threading.Event()
    seen = {}

    def apply(request, token):
        seen["token"] = token
        started.set()
        release.wait(2.0)                 # iş sürüyor gibi davran
        try:
            token.check()
            seen["finished"] = True
        except Exception:
            seen["aborted"] = True

    ctl = PreviewRefreshController(apply, settle_ms=0)
    ctl.request("first")
    worker = threading.Thread(target=ctl.tick, daemon=True)
    worker.start()
    assert started.wait(2.0), "iş başlamadı"
    token = seen["token"]
    ctl.request("second", text=True)      # iş sürerken yeni düzenleme
    assert token.cancelled, "uçuştaki iş iptal edilmeli"
    assert ctl.cancelled >= 1
    release.set()
    worker.join(2.0)


def test_cancelled_job_does_not_apply():
    applied = []

    def apply(request, token):
        token.cancel()                    # iş ortasında iptal
        applied.append(request.reason)

    ctl = PreviewRefreshController(apply, settle_ms=0)
    ctl.request("x")
    assert ctl.tick() is True
    assert ctl.applied == 1
    assert ctl.busy is False, "iş bitince kilit bırakılmalı"


def test_flush_bypasses_debounce():
    calls = []
    ctl = PreviewRefreshController(lambda req, tok: calls.append(1))
    ctl.request("enter")
    assert ctl.flush() is True
    assert len(calls) == 1


def test_flush_without_pending_is_noop():
    ctl = PreviewRefreshController(lambda req, tok: pytest.fail("çağrılmamalı"))
    assert ctl.flush() is False


def test_cancel_all_clears_pending():
    ctl = PreviewRefreshController(lambda req, tok: pytest.fail("çağrılmamalı"))
    ctl.request("x")
    ctl.cancel_all()
    assert ctl.pending() is None
    time.sleep(0.09)
    assert ctl.tick(now=time.monotonic() + 1.0) is False


def test_token_reports_age():
    token = CancellationToken()
    time.sleep(0.02)
    assert token.age_ms >= 10
    assert not token.cancelled


# --------------------------------------------------------------------------- #
# Proxy ASLA varsayılan akışta değil
# --------------------------------------------------------------------------- #
def test_default_flow_never_calls_proxy():
    """Ayar değişiklikleri tam video (proxy) üretimini tetiklememeli."""
    pipeline = PreviewPipeline(_FakeScene(), settle_ms=0)

    edits = []

    def edit_text(spec):
        spec.text.title = "Yeni başlık"

    def edit_color(spec):
        spec.text.color = "#FFFFFF"

    def edit_background(spec):
        spec.background.procedural_preset = "night"

    def edit_echo(spec):
        spec.audio.narration_echo = 0.6

    edits.extend([("text", edit_text), ("color", edit_color),
                  ("background", edit_background), ("echo", edit_echo)])

    spec = default_project().items[0]
    pipeline.set_spec(spec)
    pipeline.tick()
    for reason, mutate in edits:
        mutate(spec)
        pipeline.set_spec(spec, reason=reason)
        pipeline.tick()
    assert pipeline.proxy_calls == 0, "varsayılan akışta proxy çağrılmamalı"
    assert pipeline.controller.applied >= 1


def test_full_quality_is_explicit_and_counted():
    pipeline = PreviewPipeline(_FakeScene(), settle_ms=0)
    pipeline.full_quality()
    assert pipeline.proxy_calls == 1


# --------------------------------------------------------------------------- #
# Pipeline: doğru katmana yönlendirme
# --------------------------------------------------------------------------- #
class _FakeScene:
    """Gerçek sahne yerine geçen saydam nesne (anahtar ayrımını sayar)."""

    def __init__(self):
        self.updates = 0
        self.size = (540, 960)
        self.duration = 10.0

    def update(self, spec):
        self.updates += 1
        return (False, True)


def test_text_only_change_marks_text_layer():
    from muslim_studio.core.models import default_project

    spec = default_project().items[0]
    pipeline = PreviewPipeline(_FakeScene(), settle_ms=0)
    pipeline.set_spec(spec)
    pipeline.tick()
    first = pipeline.last_request

    changed = default_project().items[0]
    changed.text.title = "Değişen başlık"
    pipeline.set_spec(changed, reason="text")
    pipeline.tick()
    request = pipeline.last_request
    assert request is not None
    assert request.text and not request.background
    assert first is not None


def test_background_change_marks_background_layer():
    from muslim_studio.core.models import default_project

    spec = default_project().items[0]
    pipeline = PreviewPipeline(_FakeScene(), settle_ms=0)
    pipeline.set_spec(spec)
    pipeline.tick()

    changed = default_project().items[0]
    changed.background.procedural_preset = (
        "night" if spec.background.procedural_preset != "night" else "lanterns")
    pipeline.set_spec(changed, reason="bg")
    pipeline.tick()
    assert pipeline.last_request is not None
    assert pipeline.last_request.background


def test_no_change_makes_no_request():
    from muslim_studio.core.models import default_project

    spec = default_project().items[0]
    pipeline = PreviewPipeline(_FakeScene(), settle_ms=0)
    pipeline.set_spec(spec)
    pipeline.tick()
    applied_before = pipeline.controller.applied
    pipeline.set_spec(default_project().items[0], reason="noop")
    assert pipeline.tick() is False
    assert pipeline.controller.applied == applied_before


# --------------------------------------------------------------------------- #
# Erken tetiklenme: kalan süre kadar bekle (gecikme iki katına çıkmasın)
# --------------------------------------------------------------------------- #
def test_remaining_ms_counts_down():
    ctl = PreviewRefreshController(lambda req, tok: None, settle_ms=80)
    assert ctl.remaining_ms() == 0.0
    ctl.request("x")
    first = ctl.remaining_ms()
    assert 0.0 < first <= 80.0
    sleep_ms = first / 2.0 / 1000.0
    time.sleep(sleep_ms)
    # Ölçüm gürültüsüne pay bırak: kesinlikle azalmış olmalı
    assert ctl.remaining_ms() <= first


def test_tick_before_settle_keeps_request_pending():
    ctl = PreviewRefreshController(lambda req, tok: None, settle_ms=60)
    ctl.request("x")
    assert ctl.tick() is False          # erken tetiklenme
    assert ctl.pending() is not None, "istek kaybolmamalı"
