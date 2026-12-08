"""Arka plan kütüphanesi: ``backgrounds/`` klasöründe saklama, listeleme, tekrar kullanma.

Üretilen (yapay zekâ) veya içe aktarılan görseller diske yazılır, küçük bir
önizleme (thumbnail) ve meta bilgisi (``.json``) ile birlikte tutulur; böylece
aynı arka plan birden fazla videoda tekrar kullanılabilir ve prompt geçmişi
görülebilir.
"""
from __future__ import annotations

import json
import time
from dataclasses import asdict, dataclass, field
from hashlib import sha1
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from ..config import backgrounds_dir, ensure_dir
from ..core.models import slugify

SUPPORTED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}

THUMB_SIZE = (216, 384)


@dataclass
class BackgroundAsset:
    id: str
    path: str
    thumb: str = ""
    title: str = ""
    source: str = "ai"          # ai | upload | procedural
    prompt: str = ""
    model: str = ""
    created: float = 0.0
    width: int = 0
    height: int = 0
    glow_points: list = field(default_factory=list)
    note: str = ""

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "BackgroundAsset":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})


def gallery_root() -> Path:
    return ensure_dir(backgrounds_dir())


def _hash_bytes(data: bytes) -> str:
    return sha1(data).hexdigest()[:12]


def _write_thumb(image: np.ndarray, path: Path) -> None:
    """Küçük, oranı korunan PNG önizleme yazar."""
    img = Image.fromarray(image)
    img.thumbnail(THUMB_SIZE, Image.LANCZOS)
    img.save(path, format="PNG", optimize=True)


def save_image(image_bgr_or_rgb: np.ndarray, source: str = "ai", prompt: str = "",
               title: str = "", model: str = "", glow_points: list | None = None,
               rgb: bool = True, note: str = "") -> BackgroundAsset:
    """Numpy görüntüyü kütüphaneye kaydeder (PNG, kayıpsız)."""
    root = gallery_root()
    arr = image_bgr_or_rgb
    if arr.ndim == 3 and arr.shape[2] == 4:
        arr = arr[..., :3]
    if arr.dtype != np.uint8:
        arr = np.clip(arr, 0, 255).astype(np.uint8)
    if rgb:
        bgr = cv2.cvtColor(arr, cv2.COLOR_RGB2BGR)
    else:
        bgr = arr
    png_ok, buf = cv2.imencode(".png", bgr)
    if not png_ok:
        raise OSError("Görsel PNG olarak kodlanamadı.")
    data = buf.tobytes()
    asset_id = f"{int(time.time())}-{_hash_bytes(data)}"
    path = root / f"{asset_id}.png"
    path.write_bytes(data)
    thumb = root / f"{asset_id}.thumb.png"
    _write_thumb(arr, thumb)
    asset = BackgroundAsset(
        id=asset_id, path=str(path), thumb=str(thumb),
        title=title or (prompt[:60] if prompt else "Arka plan"),
        source=source, prompt=prompt, model=model, created=time.time(),
        width=int(arr.shape[1]), height=int(arr.shape[0]),
        glow_points=[[float(x), float(y)] for x, y in (glow_points or [])],
        note=note,
    )
    _write_meta(asset)
    return asset


def save_bytes(data: bytes, source: str = "ai", prompt: str = "", title: str = "",
               model: str = "", extension: str = ".jpg") -> BackgroundAsset:
    """Ham görüntü baytlarını (JPEG/PNG) kütüphaneye kaydeder."""
    arr = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if arr is None:
        raise OSError("İndirilen görüntü açılamadı (bozuk veya desteklenmeyen biçim).")
    rgb = cv2.cvtColor(arr, cv2.COLOR_BGR2RGB)
    return save_image(rgb, source=source, prompt=prompt, title=title, model=model, rgb=True)


def _write_meta(asset: BackgroundAsset) -> None:
    meta = Path(asset.path).with_suffix(".json")
    meta.write_text(json.dumps(asset.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")


def list_assets() -> list[BackgroundAsset]:
    """Kütüphanedeki arka planları (en yeniden eskiye) döndürür."""
    root = gallery_root()
    assets: list[BackgroundAsset] = []
    for meta in sorted(root.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True):
        try:
            asset = BackgroundAsset.from_dict(json.loads(meta.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            continue
        if not Path(asset.path).exists():
            continue
        if not asset.thumb or not Path(asset.thumb).exists():
            try:
                img = cv2.imdecode(np.fromfile(asset.path, np.uint8), cv2.IMREAD_COLOR)
                if img is not None:
                    asset.thumb = str(Path(asset.path).with_suffix(".thumb.png"))
                    _write_thumb(cv2.cvtColor(img, cv2.COLOR_BGR2RGB), Path(asset.thumb))
            except OSError:
                continue
        assets.append(asset)
    return assets


def delete_asset(asset: BackgroundAsset) -> None:
    for path in (asset.path, asset.thumb, str(Path(asset.path).with_suffix(".json"))):
        if not path:
            continue
        try:
            Path(path).unlink(missing_ok=True)
        except OSError:
            pass


def import_image(path: str | Path) -> BackgroundAsset:
    """Kullanıcının kendi görselini kütüphaneye kopyalar."""
    src = Path(path)
    if src.suffix.lower() not in SUPPORTED_IMAGE_EXTENSIONS:
        raise OSError(f"Desteklenmeyen görsel biçimi: {src.suffix}")
    data = src.read_bytes()
    asset = save_bytes(data, source="upload", title=src.stem)
    asset.title = src.stem
    _write_meta(asset)
    return asset


def load_image(path: str | Path, rgb: bool = True) -> np.ndarray:
    """Görseli numpy dizisi olarak okur (Türkçe karakterli yollar için güvenli)."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Görsel bulunamadı: {p}")
    arr = cv2.imdecode(np.fromfile(str(p), dtype=np.uint8), cv2.IMREAD_COLOR)
    if arr is None:
        # Pillow yedeği (ör. 16-bit PNG)
        img = Image.open(str(p)).convert("RGB")
        arr = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2BGR)
    return cv2.cvtColor(arr, cv2.COLOR_BGR2RGB) if rgb else arr


def procedural_name(preset: str) -> str:
    return f"prosedurel-{slugify(preset, 20)}"
