"""Taslaklar: her proje otomatik kaydedilir; liste/aç/sil/yeniden adlandır/çoğalt.

Depolama (``%APPDATA%\\MuslimStudio\\drafts``)::

    drafts/
      index.json          # [{"id", "title", "updated", "created", "done", "thumb"}, ...]
      <id>.json           # proje dosyası (Project.to_dict())
      <id>.png            # küçük resim (önizleme karesi, 180x320)

* Otomatik kaydetme: içerik değiştikçe (kısa bir gecikmeyle) yazılır.
* "Tamamlandı" etiketi: başarılı render sonrası işaretlenir.
* Her işlem atomiktir (geçici dosya + ``os.replace``): yarım dosya kalmaz.
"""
from __future__ import annotations

import json
import os
import shutil
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from .models import Project, VideoSpec

INDEX_VERSION = 1


def drafts_dir() -> Path:
    from muslim_studio.config import app_home

    path = app_home() / "drafts"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _index_path() -> Path:
    return drafts_dir() / "index.json"


def _atomic_write(path: Path, data: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(data, encoding="utf-8")
    os.replace(tmp, path)


@dataclass
class DraftInfo:
    id: str
    title: str = "Adsız taslak"
    created: float = 0.0
    updated: float = 0.0
    done: bool = False                 # yayımlandı / render tamamlandı
    thumb: str = ""                    # küçük resim dosya adı
    duration: float = 17.0
    item_count: int = 1
    summary: str = ""                 # "17 sn · prosedürel · yerleşik müzik"

    @property
    def path(self) -> Path:
        return drafts_dir() / f"{self.id}.json"

    @property
    def thumb_path(self) -> Path | None:
        if not self.thumb:
            return None
        candidate = drafts_dir() / self.thumb
        return candidate if candidate.is_file() else None

    def date_label(self) -> str:
        if not self.updated:
            return ""
        return time.strftime("%d.%m.%Y %H:%M", time.localtime(self.updated))

    def subtitle(self) -> str:
        """Liste ikinci satırı: tarih · kısa özet · “Tamamlandı”."""
        parts = [self.date_label()]
        if self.summary:
            parts.append(self.summary)
        text = "  ·  ".join(p for p in parts if p)
        if self.done:
            text += "   ✓ Tamamlandı"
        return text

    def to_dict(self) -> dict:
        return {"id": self.id, "title": self.title, "created": self.created,
                "updated": self.updated, "done": self.done, "thumb": self.thumb,
                "duration": self.duration, "item_count": self.item_count,
                "summary": self.summary}

    @classmethod
    def from_dict(cls, data: dict) -> "DraftInfo":
        return cls(
            id=str(data.get("id") or uuid.uuid4().hex[:10]),
            title=str(data.get("title") or "Adsız taslak"),
            created=float(data.get("created") or 0.0),
            updated=float(data.get("updated") or 0.0),
            done=bool(data.get("done")),
            thumb=str(data.get("thumb") or ""),
            duration=float(data.get("duration") or 17.0),
            item_count=int(data.get("item_count") or 1),
        )


def load_index() -> list[DraftInfo]:
    path = _index_path()
    if not path.is_file():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items = payload.get("drafts") if isinstance(payload, dict) else payload
    if not isinstance(items, list):
        return []
    drafts = []
    for entry in items:
        if isinstance(entry, dict):
            info = DraftInfo.from_dict(entry)
            if info.path.is_file():          # dosyası silinmişse gösterme
                drafts.append(info)
    drafts.sort(key=lambda d: d.updated, reverse=True)
    return drafts


def save_index(drafts: list[DraftInfo]) -> None:
    payload = {"version": INDEX_VERSION, "drafts": [d.to_dict() for d in drafts]}
    _atomic_write(_index_path(), json.dumps(payload, ensure_ascii=False, indent=1))


def find(draft_id: str) -> DraftInfo | None:
    for info in load_index():
        if info.id == draft_id:
            return info
    return None


def title_for(project: Project) -> str:
    if project.items:
        spec = project.items[0]
        title = (spec.text.title or spec.name or "").strip()
        if title:
            return title[:80]
    return "Adsız taslak"


def save_project(project: Project, draft_id: str | None = None, *,
                 done: bool | None = None, thumb: bytes | None = None) -> DraftInfo:
    """Projeyi taslak olarak kaydeder (yoksa oluşturur)."""
    drafts = load_index()
    now = time.time()
    info = None
    if draft_id:
        info = next((d for d in drafts if d.id == draft_id), None)
    if info is None:
        info = DraftInfo(id=draft_id or uuid.uuid4().hex[:10], created=now)
        drafts.append(info)
    info.title = title_for(project)
    info.updated = now
    info.duration = float(project.items[0].duration) if project.items else 17.0
    info.item_count = len(project.items)
    info.summary = spec_summary(project)
    if done is not None:
        info.done = bool(done)
    if thumb:
        name = f"{info.id}.png"
        target = drafts_dir() / name
        tmp = target.with_suffix(".png.tmp")
        try:
            tmp.write_bytes(thumb)
            os.replace(tmp, target)
            info.thumb = name
        except OSError:
            pass
    _atomic_write(info.path, json.dumps(project.to_dict(), ensure_ascii=False, indent=1))
    save_index(drafts)
    return info


def load_project(draft_id: str) -> Project | None:
    info = find(draft_id)
    if info is None:
        return None
    try:
        return Project.load(info.path)
    except (OSError, ValueError, json.JSONDecodeError):
        return None


def delete(draft_id: str) -> bool:
    drafts = load_index()
    info = next((d for d in drafts if d.id == draft_id), None)
    if info is None:
        return False
    for path in (info.path, drafts_dir() / f"{draft_id}.png"):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    save_index([d for d in drafts if d.id != draft_id])
    return True


def rename(draft_id: str, new_title: str) -> bool:
    drafts = load_index()
    info = next((d for d in drafts if d.id == draft_id), None)
    if info is None:
        return False
    title = (new_title or "").strip()[:80]
    if not title:
        return False
    info.title = title
    # Proje içindeki başlığı da güncelle (tek video varsa)
    project = load_project(draft_id)
    if project is not None:
        if project.items:
            project.items[0].text.title = title
        try:
            _atomic_write(info.path, json.dumps(project.to_dict(), ensure_ascii=False, indent=1))
        except OSError:
            return False
    info.updated = time.time()
    save_index(drafts)
    return True


def duplicate(draft_id: str) -> DraftInfo | None:
    info = find(draft_id)
    if info is None:
        return None
    project = load_project(draft_id)
    if project is None:
        return None
    new_id = uuid.uuid4().hex[:10]
    clone = Project.from_dict(project.to_dict())
    for spec in clone.items:
        spec.id = uuid.uuid4().hex[:10]
    thumb = None
    source_thumb = drafts_dir() / f"{draft_id}.png"
    if source_thumb.is_file():
        try:
            thumb = source_thumb.read_bytes()
        except OSError:
            thumb = None
    now = time.time()
    drafts = load_index()
    copy = DraftInfo(id=new_id, title=f"{info.title} (kopya)"[:80], created=now,
                     updated=now, done=False, duration=info.duration,
                     item_count=info.item_count)
    if thumb:
        name = f"{new_id}.png"
        try:
            shutil.copyfile(source_thumb, drafts_dir() / name)
            copy.thumb = name
        except OSError:
            pass
    for spec in clone.items:
        if spec.text.title:
            spec.text.title = f"{spec.text.title} (kopya)"[:80]
            break
    try:
        _atomic_write(copy.path, json.dumps(clone.to_dict(), ensure_ascii=False, indent=1))
    except OSError:
        return None
    drafts.append(copy)
    save_index(drafts)
    return copy


def start_new(project: Project) -> DraftInfo:
    """Yeni proje için ilk taslağı oluşturur/kaydeder."""
    return save_project(project)


def spec_summary(project: Project) -> str:
    """Liste için kısa açıklama: süre · sahne · müzik."""
    if not project.items:
        return ""
    spec: VideoSpec = project.items[0]
    parts = [f"{spec.duration:.0f} sn",
             {"ai": "yapay zekâ", "image": "görsel", "procedural": "prosedürel"}
             .get(spec.background.mode, spec.background.mode)]
    mode = getattr(spec.music, "mode", "none")
    parts.append({"builtin": "yerleşik müzik", "ai": "Lyria", "library": "kütüphane",
                  "none": "sessiz"}.get(mode, mode))
    return " · ".join(parts)


__all__ = ["DraftInfo", "drafts_dir", "load_index", "save_index", "save_project",
           "load_project", "delete", "rename", "duplicate", "find", "start_new",
           "spec_summary", "title_for", "INDEX_VERSION"]
