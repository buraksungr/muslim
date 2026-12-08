#!/usr/bin/env bash
# ===================================================================
#  Muslim Studio — Linux/macOS geliştirme betiği
#  (Asıl hedef Windows'tur; bu betik geliştirme ve test içindir.
#   Lisanslı bağımlılık yoktur, hepsi ücretsizdir.)
# ===================================================================
set -euo pipefail
cd "$(dirname "$0")"

PY=${PYTHON:-python3}

echo "=== Muslim Studio — geliştirme ortamı ==="
if [ ! -d .venv ]; then
  echo "[1/4] Sanal ortam oluşturuluyor…"
  "$PY" -m venv .venv
fi
# shellcheck disable=SC1091
source .venv/bin/activate

echo "[2/4] Bağımlılıklar kuruluyor…"
python -m pip install --upgrade pip --quiet
python -m pip install -r requirements-dev.txt

echo "[3/4] Ortam testi…"
python -m muslim_studio --selftest || true

echo "[4/4] Uygulama başlatılıyor (arayüz için ekran gerekir)…"
if [ "${1:-}" = "--test" ]; then
  python -m pytest -m "not slow"
else
  python -m muslim_studio
fi
