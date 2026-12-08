"""Demo/örnek üretim aracı (geliştirici yardımcısı, GUI gerekmez).

Kullanım:
    python tools/make_demo.py                    # örnek videoyu üretir
    python tools/make_demo.py --only-frames      # sadece önizleme kareleri
    python tools/make_demo.py --duration 15 --preset night

Bunun amacı hattı komut satırından test etmek ve README için örnek
kareler/video üretmektir.
"""
from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402

from shorts_studio.backgrounds import procedural  # noqa: E402
from shorts_studio.core.models import VideoSpec  # noqa: E402
from shorts_studio.core.renderer import preview_frame, render_video  # noqa: E402
from shorts_studio.core.runner import JobContext  # noqa: E402

SAMPLE_BODY = (
    "Rabbin seni terk etmedi ve sana darılmadı.\n"
    "Gerçekten güçlükle beraber bir kolaylık vardır.\n"
    "Muhakkak güçlükle beraber bir kolaylık vardır.\n"
    "Öyleyse boş kaldığın vakit yine yorul.\n"
    "Ve yalnız Rabbine yönel."
)


def demo_spec(duration: float = 17.0, preset: str = "archway") -> VideoSpec:
    spec = VideoSpec()
    spec.duration = duration
    spec.name = "Demo — İnşirah"
    spec.background.mode = "procedural"
    spec.background.procedural_preset = preset
    spec.background.seed = 94
    _, points = procedural.render(preset, 108, 192, seed=94)
    spec.background.glow_points = points
    spec.text.title = "İnşirah Suresi"
    spec.text.subtitle = "(94. Sure)"
    spec.text.body = SAMPLE_BODY
    spec.overlay.title = "İnşirah Suresi — sabır ve kolaylık #shorts"
    spec.overlay.description = "İnşirah Suresi'nin Türkçe mealiyle kısa bir tefekkür videosu."
    spec.overlay.hashtags = ["shorts", "ayet", "insirah", "kuran"]
    return spec


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Shorts Studio demo üretici")
    parser.add_argument("--out", default=str(ROOT / "demo_output"), help="çıktı klasörü")
    parser.add_argument("--duration", type=float, default=17.0)
    parser.add_argument("--preset", default="archway", choices=sorted(procedural.PRESETS))
    parser.add_argument("--crf", type=int, default=20)
    parser.add_argument("--only-frames", action="store_true", help="video yerine kare üret")
    args = parser.parse_args(argv)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    spec = demo_spec(args.duration, args.preset)

    (out / "frames").mkdir(exist_ok=True)
    for name, ratio in (("00_baslangic", 0.02), ("01_baslik", 0.12),
                        ("02_orta", 0.45), ("03_son", 0.80), ("04_bitis", 0.99)):
        t0 = time.time()
        frame = preview_frame(spec, ratio, size=(540, 960))
        cv2.imwrite(str(out / "frames" / f"{name}.png"),
                    cv2.cvtColor(frame, cv2.COLOR_RGB2BGR))
        print(f"  kare {name}: {time.time() - t0:.2f} sn")

    if args.only_frames:
        print("Kareler hazır:", out / "frames")
        return 0

    def progress(value: float, message: str) -> None:
        if value >= 0:
            bar = int(value // 4)
            print(f"\r  [{'#' * bar}{'.' * (25 - bar)}] {value:5.1f}%  {message[:52]:<52}",
                  end="", flush=True)

    result = render_video(spec, out, {}, JobContext(progress_cb=progress), crf=args.crf)
    print(f"\n  Video: {result.video_path}")
    print(f"  Süre: {result.elapsed:.1f} sn render · {result.frames} kare · "
          f"{result.duration:.0f} sn video")
    if result.sidecar_path:
        print(f"  Yan dosya: {result.sidecar_path.name}")
    for warning in result.warnings:
        print("  ⚠", warning)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
