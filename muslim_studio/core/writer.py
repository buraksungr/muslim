"""FFmpeg süreç yönetimi: ham RGB kareler stdin'e pipe'lanır.

* FFmpeg ikilisi ``imageio-ffmpeg`` ile gelir → kullanıcı ayrıca kurmaz.
* Kodlama: libx264, yuv420p, crf 18, +faststart, 30 fps.
* Ses: opsiyonel; 1 sn fade-in/out, döngülü kaynak, ``-shortest`` ile kırpılır.
* İptal: ``terminate()`` + stdin kapatma; yarım dosya silinir.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
from dataclasses import dataclass
from pathlib import Path

from .audio import AUDIO_PIPELINE, is_audio_file


class WriterError(RuntimeError):
    pass


def resolve_ffmpeg() -> str | None:
    """FFmpeg ikilisini şu sırayla arar:

    1. ``MUSLIM_STUDIO_FFMPEG`` ortam değişkeni
    2. PyInstaller paketi: ``sys._MEIPASS/imageio_ffmpeg/binaries`` (Windows'ta .exe)
       — bu klasör spec dosyasında açıkça ``datas`` olarak eklenir
    3. ``imageio_ffmpeg.get_ffmpeg_exe()`` (kurulu paket / sistem)
    4. Sistem PATH'indeki ``ffmpeg``
    """
    env = os.environ.get("MUSLIM_STUDIO_FFMPEG")
    if env and Path(env).exists():
        return env

    def _first_valid(paths) -> str | None:
        for candidate in paths:
            try:
                if (candidate.is_file() and candidate.stat().st_size > 1_000_000
                        and (candidate.suffix.lower() in (".exe", "") or
                             os.name != "nt" and os.access(candidate, os.X_OK))):
                    return str(candidate)
            except OSError:
                continue
        return None

    roots: list[Path] = []
    frozen_root = getattr(sys, "_MEIPASS", None)
    if frozen_root:
        roots.append(Path(frozen_root))
    roots.append(Path(sys.executable).resolve().parent)
    for root in roots:
        found = _first_valid(sorted((root / "imageio_ffmpeg" / "binaries").glob("ffmpeg*")))
        if found:
            return found
        found = _first_valid(sorted(root.glob("ffmpeg*.exe")))
        if found:
            return found

    try:
        import imageio_ffmpeg

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and Path(exe).exists():
            return exe
    except Exception:  # noqa: BLE001 - aşağıdaki yedeğe geç
        pass
    return shutil.which("ffmpeg")


def _ffmpeg_exe() -> str:
    exe = resolve_ffmpeg()
    if not exe:
        raise WriterError(
            "FFmpeg bulunamadı. `pip install imageio-ffmpeg` kurun ya da "
            "MUSLIM_STUDIO_FFMPEG ortam değişkeniyle ffmpeg yolunu belirtin."
        )
    return exe


def ffmpeg_path() -> str:
    return _ffmpeg_exe()


def _creation_flags() -> int:
    """Windows'ta konsol penceresi açılmasını engelle."""
    if sys.platform.startswith("win"):
        return getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    return 0


@dataclass
class EncodeOptions:
    width: int = 1080
    height: int = 1920
    fps: int = 30
    duration: float = 17.0
    crf: int = 18
    preset: str = "medium"
    audio_path: str = ""
    audio_volume: float = 0.45
    audio_fade_in: float = 1.0
    audio_fade_out: float = 1.0
    audio_loop: bool = True
    #: Hazırlanmış müzik WAV'ı (süre/fade Python tarafında uygulanmış)
    music_path: str = ""
    music_volume: float = 0.22
    #: ``True``: müzik girişi **hazır karışımdır** (müzik + anlatım + yankı,
    #: loudnorm uygulanmış). Bu durumda ek fade/döngü/limiter uygulanmaz.
    music_only: bool = False
    #: Konuşma/müzik karışımına uygulanacak loudnorm (final ≈ −14 LUFS, −1,5 dBTP)
    loudnorm: bool = True
    #: Hedef ses yüksekliği (LUFS) ve gerçek tepe (dBTP)
    target_lufs: float = -14.0
    target_true_peak: float = -1.5
    threads: int = 0


def probe_audio(path: str) -> tuple[bool, str]:
    """Ses dosyasının FFmpeg tarafından çözülebildiğini hızlıca doğrular."""
    if not is_audio_file(path):
        return False, "Geçerli bir ses dosyası seçilmedi."
    exe = _ffmpeg_exe()
    cmd = [exe, "-hide_banner", "-v", "error", "-i", path, "-t", "0.4", "-f", "null", "-"]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=25,
                              creationflags=_creation_flags())
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, f"Ses dosyası denetlenemedi: {exc}"
    if proc.returncode != 0:
        msg = (proc.stderr or "").strip().splitlines()
        return False, "Ses dosyası çözülemedi: " + (msg[-1] if msg else "bilinmeyen hata")
    return True, ""


class VideoWriter:
    """Ham RGB kareleri MP4'e yazar."""

    def __init__(self, output_path: str | Path, options: EncodeOptions):
        self.output = Path(output_path)
        self.opts = options
        self.proc: subprocess.Popen | None = None
        self._stderr_tail: list[str] = []
        self._stderr_thread: threading.Thread | None = None
        self._closed = False
        self._frames = 0
        self.audio_used = False
        self.warnings: list[str] = []

    # ------------------------------------------------------------------ #
    def _build_command(self, with_audio: bool, has_music: bool | None = None) -> list[str]:
        o = self.opts
        cmd = [
            _ffmpeg_exe(), "-y", "-hide_banner", "-nostdin", "-loglevel", "error",
            "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-s", f"{o.width}x{o.height}", "-r", str(o.fps),
            "-i", "pipe:0",
        ]
        with_music = (has_music if has_music is not None
                      else bool(o.music_path) and Path(o.music_path).is_file())
        if with_audio:
            if o.audio_loop:
                cmd += ["-stream_loop", "-1"]
            cmd += ["-i", o.audio_path]
        if with_music:
            cmd += ["-i", o.music_path]
        cmd += ["-map", "0:v:0"]

        # Ses girişlerinin indeksi: 1 = ambiyans (varsa), sonra müzik
        next_index = 1
        ambience_index = None
        if with_audio:
            ambience_index = next_index
            next_index += 1
        music_index = next_index if with_music else None

        if with_audio and with_music and ambience_index is not None:
            # Ambiyans + müzik harmanı: yumuşak limiter ile klip yok
            fade_out_start = max(0.0, o.duration - o.audio_fade_out)
            pipeline = (
                AUDIO_PIPELINE.format(
                    index=ambience_index,
                    volume=f"{o.audio_volume:.3f}", duration=f"{o.duration:.3f}",
                    fade_in=f"{min(o.audio_fade_in, o.duration):.3f}",
                    fade_out_start=f"{fade_out_start:.3f}",
                    fade_out=f"{min(o.audio_fade_out, o.duration):.3f}",
                ).replace("[aout]", "[amb]")
                + f";[{music_index}:a]volume={o.music_volume:.3f},"
                  f"atrim=0:{o.duration:.3f},asetpts=N/SR/TB[mus];"
                  f"[amb][mus]amix=inputs=2:duration=first:dropout_transition=0:"
                  f"normalize=0,alimiter=limit=0.95,"
                  f"atrim=0:{o.duration:.3f},asetpts=N/SR/TB"
                  + (f",loudnorm=I={o.target_lufs:g}:TP={o.target_true_peak:g}:LRA=11"
                     if o.loudnorm else "")
                  + "[aout]"
            )
        elif with_music and music_index is not None and o.music_only:
            # Hazır karışım (proxy önizleme): fade/loop/loudnorm Python
            # tarafında uygulandı; burada yalnızca güvenlik seviyesi.
            pipeline = (
                f"[{music_index}:a]volume={o.music_volume:.3f},"
                f"atrim=0:{o.duration:.3f},asetpts=N/SR/TB[aout]"
            )
        elif with_music and music_index is not None:
            # Yalnızca müzik: süre/fade hazır WAV'da; burada ses seviyesi
            # + opsiyonel loudnorm (final karışım hedefi ≈ −14 LUFS)
            loudnorm = (f",loudnorm=I={o.target_lufs:g}:TP={o.target_true_peak:g}:LRA=11"
                        if o.loudnorm else "")
            pipeline = (
                f"[{music_index}:a]volume={o.music_volume:.3f},"
                f"atrim=0:{o.duration:.3f},asetpts=N/SR/TB{loudnorm}[aout]"
            )
        else:
            fade_out_start = max(0.0, o.duration - o.audio_fade_out)
            pipeline = AUDIO_PIPELINE.format(
                index=ambience_index or 1,
                volume=f"{o.audio_volume:.3f}", duration=f"{o.duration:.3f}",
                fade_in=f"{min(o.audio_fade_in, o.duration):.3f}",
                fade_out_start=f"{fade_out_start:.3f}",
                fade_out=f"{min(o.audio_fade_out, o.duration):.3f}",
            )
        if with_audio or with_music:
            cmd += ["-filter_complex", pipeline, "-map", "[aout]",
                    "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
        cmd += [
            "-c:v", "libx264", "-preset", o.preset, "-crf", str(o.crf),
            "-pix_fmt", "yuv420p", "-profile:v", "high", "-level", "4.2",
            "-movflags", "+faststart", "-g", str(max(2, o.fps * 2)),
            "-shortest", "-t", f"{o.duration:.3f}",
        ]
        if o.threads > 0:
            cmd += ["-threads", str(o.threads)]
        cmd += [str(self.output)]
        return cmd

    def _spawn(self, with_audio: bool, has_music: bool = False) -> subprocess.Popen:
        cmd = self._build_command(with_audio, has_music)
        self._stderr_tail = []
        proc = subprocess.Popen(
            cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE, bufsize=0, creationflags=_creation_flags(),
        )

        def _drain():
            assert proc.stderr is not None
            for raw in iter(proc.stderr.readline, b""):
                line = raw.decode("utf-8", "replace").strip()
                if line:
                    self._stderr_tail.append(line)
                    if len(self._stderr_tail) > 40:
                        self._stderr_tail.pop(0)

        self._stderr_thread = threading.Thread(target=_drain, name="ffmpeg-stderr", daemon=True)
        self._stderr_thread.start()
        return proc

    # ------------------------------------------------------------------ #
    def start(self) -> None:
        self.output.parent.mkdir(parents=True, exist_ok=True)
        want_audio = is_audio_file(self.opts.audio_path)
        has_music = bool(self.opts.music_path) and Path(self.opts.music_path).is_file()
        if want_audio:
            ok, message = probe_audio(self.opts.audio_path)
            if not ok:
                self.warnings.append(f"Ses eklenmedi: {message}")
                want_audio = False
        # Müzik varsa ses kanalı müzikle açılır
        self.proc = self._spawn(want_audio, has_music)
        self.audio_used = want_audio or has_music

    def write(self, frame) -> None:
        if self.proc is None or self.proc.stdin is None:
            raise WriterError("FFmpeg başlatılmadı.")
        try:
            self.proc.stdin.write(memoryview(frame).cast("B"))
        except (BrokenPipeError, OSError) as exc:
            detail = " | ".join(self._stderr_tail[-4:])
            raise WriterError(f"FFmpeg kare yazarken durdu: {detail or exc}") from exc
        self._frames += 1

    @property
    def frames_written(self) -> int:
        return self._frames

    def close(self, cancelled: bool = False) -> Path:
        if self._closed:
            return self.output
        self._closed = True
        proc = self.proc
        ok = True
        if proc is not None:
            try:
                if proc.stdin is not None and not proc.stdin.closed:
                    proc.stdin.close()
            except (BrokenPipeError, OSError):
                pass
            try:
                proc.wait(timeout=180)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=15)
            ok = proc.returncode == 0
            if self._stderr_thread is not None:
                self._stderr_thread.join(timeout=2.0)
            self.proc = None
        if cancelled or not ok:
            self._cleanup_partial()
            if cancelled:
                return self.output
            detail = " | ".join(self._stderr_tail[-6:]) or "bilinmeyen hata"
            raise WriterError(f"FFmpeg kodlamayı tamamlayamadı: {detail}")
        if not self.output.exists() or self.output.stat().st_size < 1024:
            raise WriterError("Çıktı dosyası oluşmadı veya boş.")
        return self.output

    def abort(self) -> None:
        """Hata/iptal durumunda süreci zorla kapat ve yarım dosyayı sil."""
        if self.proc is not None:
            try:
                if self.proc.stdin and not self.proc.stdin.closed:
                    self.proc.stdin.close()
            except (BrokenPipeError, OSError):
                pass
            try:
                self.proc.terminate()
                self.proc.wait(timeout=8)
            except (subprocess.TimeoutExpired, OSError):
                try:
                    self.proc.kill()
                except OSError:
                    pass
            self.proc = None
        self._closed = True
        self._cleanup_partial()

    def _cleanup_partial(self) -> None:
        try:
            self.output.unlink(missing_ok=True)
        except OSError:
            pass

    def __enter__(self) -> "VideoWriter":
        self.start()
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        if exc_type is not None:
            self.abort()
        else:
            self.close()


def ffmpeg_info() -> dict:
    """Tanılama için FFmpeg sürüm bilgisi."""
    exe = ffmpeg_path()
    try:
        out = subprocess.run([exe, "-version"], capture_output=True, text=True, timeout=15,
                             creationflags=_creation_flags()).stdout.splitlines()
        version = out[0] if out else ""
    except (OSError, subprocess.TimeoutExpired):
        version = ""
    return {"path": exe, "version": version, "exists": Path(exe).exists(),
            "disk": shutil.disk_usage(Path(exe).resolve().anchor or "/").free}
