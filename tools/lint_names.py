"""Tanımsız/kopyala-yapıştır hataları CI'da kırar: F821 (undefined name) ve
F811 (redefinition).

Neden pyflakes? Windows CI'da tek ek bağımlılık; ruff'ın F821 kuralı için
ayrı yapılandırma gerekmiyor. pyflakes zaten "kullanılmayan import" gibi
gürültülü uyarılar da üretir — bu betik yalnızca **ciddi** olanları süzer,
böylece mevcut kod tabanını toptan düzeltmeye gerek kalmaz ve CI yeşil kalır.

Kullanım::

    python tools/lint_names.py            # hata varsa çıkış kodu 1
    python tools/lint_names.py --all      # tüm pyflakes uyarıları
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

#: Sadece bunlar build'i kırar: F821 (tanımsız ad) ve F811 (yeniden tanım).
#: Kullanılmayan import/değişken gibi stil uyarıları build'i KIRMAZ.
CRITICAL = (
    "undefined name",          # F821
    "redefinition of unused",  # F811
)

ROOTS = ("muslim_studio", "tests", "tools")


def collect() -> list[str]:
    files: list[str] = []
    for root in ROOTS:
        base = Path(root)
        if base.is_dir():
            files.extend(str(p) for p in sorted(base.rglob("*.py")))
    return files


def main(argv: list[str]) -> int:
    show_all = "--all" in argv
    files = collect()
    if not files:
        print("lint_names: taranacak dosya bulunamadı")
        return 0
    proc = subprocess.run([sys.executable, "-m", "pyflakes", *files],
                          capture_output=True, text=True)
    lines = [line for line in (proc.stdout + proc.stderr).splitlines() if line.strip()]
    if show_all:
        for line in lines:
            print(line)
    critical = [line for line in lines if any(key in line for key in CRITICAL)]
    if critical:
        print("::error title=Python-ad-hatasi::Tanımsız ad / gölgeleme bulundu:")
        for line in critical:
            print(line)
        return 1
    print(f"lint_names: {len(files)} dosya tarandı · tanımsız ad yok "
          f"(toplam {len(lines)} stil uyarısı yok sayıldı)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
