"""Statik denetim: alt süreç çağrıları **tek geçiş noktasından** yapılmalı.

Kullanıcı geri bildirimi (v1.2.0): "Ara sıra ekranın ortasında terminal (konsol)
penceresi açılıyor." Nedeni, konsolsuz (``console=False``) Windows uygulamasından
``CREATE_NO_WINDOW`` olmadan başlatılan ffmpeg/ffprobe/explorer gibi süreçlerdir.

Kural: ``subprocess`` (ve ``os.system``/``os.popen``) yalnızca
``muslim_studio/core/subproc.py`` içinde kullanılabilir. Diğer dosyalar
``muslim_studio.core.subproc`` üzerinden çağırır.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "muslim_studio"
#: Tek izinli dosya
ALLOWED = {"subproc.py"}
#: Bu isimler yasak (modül düzeyinde import edilip çağrılmamalı)
FORBIDDEN_MODULES = {"subprocess"}
FORBIDDEN_CALLS = {"os.system", "os.popen", "os.spawnv", "os.spawnl", "pty.spawn"}
#: Yalnızca tip ipuçlarında geçebilecek kullanımlar (ör. ``subprocess.Popen``)
TYPE_ONLY_OK = True


def _iter_python_files():
    for path in sorted(PACKAGE.rglob("*.py")):
        if path.name in ALLOWED:
            continue
        if "__pycache__" in path.parts:
            continue
        yield path


def _attribute_name(node: ast.AST) -> str:
    """``os.system`` gibi noktalı adı üretir."""
    parts: list[str] = []
    current = node
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if isinstance(current, ast.Name):
        parts.append(current.id)
    return ".".join(reversed(parts))


def _annotation_nodes(tree: ast.AST) -> set[int]:
    """Tip ipucu (annotation) içindeki düğüm kimlikleri — gerçek çağrı değiller."""
    ids: set[int] = set()

    def visit_annotation(annotation):
        for sub in ast.walk(annotation):
            ids.add(id(sub))

    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for arg in list(node.args.args) + list(node.args.kwonlyargs):
                if arg.annotation is not None:
                    visit_annotation(arg.annotation)
            if node.returns is not None:
                visit_annotation(node.returns)
        elif isinstance(node, ast.AnnAssign) and node.annotation is not None:
            visit_annotation(node.annotation)
    return ids


def _problems(path: Path) -> list[str]:
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    annotation_ids = _annotation_nodes(tree)
    found: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.name.split(".")[0] in FORBIDDEN_MODULES:
                    found.append(f"{path.relative_to(ROOT)}:{node.lineno}: "
                                 f"'import {alias.name}' — subproc kullanın")
        elif isinstance(node, ast.ImportFrom):
            module = (node.module or "").split(".")[0]
            if module in FORBIDDEN_MODULES:
                found.append(f"{path.relative_to(ROOT)}:{node.lineno}: "
                             f"'from {node.module} import ...' — subproc kullanın")
        elif isinstance(node, ast.Call):
            if id(node) in annotation_ids:
                continue
            name = _attribute_name(node.func)
            if name in FORBIDDEN_CALLS:
                found.append(f"{path.relative_to(ROOT)}:{node.lineno}: "
                             f"'{name}()' — subproc.detach/popen kullanın")
    return found


def test_no_direct_subprocess_calls_outside_helper():
    problems: list[str] = []
    for path in _iter_python_files():
        problems.extend(_problems(path))
    assert not problems, (
        "Alt süreç çağrıları tek geçiş noktasından geçmeli "
        "(muslim_studio/core/subproc.py). Konsol penceresi açılmasın:\n  "
        + "\n  ".join(problems)
    )


def _binds_name(tree: ast.AST, name: str) -> bool:
    """Modülde ya da herhangi bir kapsamda ``name`` bağlanıyor mu?"""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any((a.asname or a.name.split(".")[0]) == name for a in node.names):
                return True
        elif isinstance(node, ast.ImportFrom):
            if any((a.asname or a.name) == name for a in node.names):
                return True
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = (node.args.posonlyargs + node.args.args + node.args.kwonlyargs)
            names = [arg.arg for arg in args]
            if node.args.kwarg is not None:
                names.append(node.args.kwarg.arg)
            if name in names:
                return True
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store):
            if node.id == name:
                return True
    return False


def test_every_module_using_subproc_imports_it():
    """``subproc.X`` kullanan her modül ``subproc`` adını **bağlamalı**.

    v1.2.1 regresyonu: ``music_audio``/``render_test`` ``subprocess`` yerine
    ``subproc`` çağıracak biçimde güncellendi ama import satırı eklenmedi.
    Birim testleri bu yolu çalıştırmadığı için hata ancak CI'daki gerçek render
    testinde (``NameError: name 'subproc' is not defined``) ortaya çıktı.
    """
    problems: list[str] = []
    for path in _iter_python_files():
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        uses = [n for n in ast.walk(tree)
                if isinstance(n, ast.Name) and n.id == "subproc"
                and isinstance(n.ctx, ast.Load)]
        if uses and not _binds_name(tree, "subproc"):
            problems.append(f"{path.relative_to(ROOT)}:{uses[0].lineno}: "
                            f"'subproc' kullanılıyor ama import edilmemiş")
    assert not problems, (
        "Eksik 'subproc' import'u (NameError) — 'from . import subproc' ekleyin:\n  "
        + "\n  ".join(problems)
    )


@pytest.mark.parametrize("module_name", [
    "muslim_studio.core.music_audio",
    "muslim_studio.render_test",
    "muslim_studio.core.writer",
    "muslim_studio.core.mix",
    "muslim_studio.core.preview_video",
])
def test_modules_expose_subproc(module_name):
    """Regresyon: bu modüller ``subproc`` adını gerçekten taşımalı (import anında).

    ``text_timing`` burada yok: modülü saf (Qt/cv2'siz) tutmak için ``subproc``
    yalnızca ``detect_speech`` içinde tembel olarak içe aktarılır; o dosya
    yukarıdaki AST denetimiyle kapsanıyor.
    """
    import importlib

    module = importlib.import_module(module_name)
    assert hasattr(module, "subproc"), f"{module_name} 'subproc' içe aktarmıyor"
    assert module.subproc is importlib.import_module("muslim_studio.core.subproc")


def test_music_audio_prepare_file_uses_hidden_runner(tmp_path):
    """``prepare_file`` gerçek FFmpeg yolunu ``subproc.run`` üzerinden kullanmalı."""
    import numpy as np

    from muslim_studio.core import music_audio

    ffmpeg = None
    from muslim_studio.core.writer import resolve_ffmpeg

    ffmpeg = resolve_ffmpeg()
    if not ffmpeg:
        pytest.skip("FFmpeg yok")

    # 1 sn'lik gerçek bir WAV kaynak üret
    src = tmp_path / "kaynak.wav"
    sr = music_audio.SAMPLE_RATE
    t = np.linspace(0, 1.0, sr, endpoint=False, dtype=np.float32)
    tone = np.stack([np.sin(2 * np.pi * 220 * t), np.sin(2 * np.pi * 330 * t)], axis=1) * 0.2
    from muslim_studio.core.music_library import write_wav

    write_wav(src, tone, sr)

    calls: list = []
    real_run = music_audio.subproc.run

    def spy(cmd, **kwargs):
        calls.append(cmd)
        return real_run(cmd, **kwargs)

    music_audio.subproc.run = spy
    try:
        out = music_audio.prepare_file(src, 2.0, tmp_path / "hazir.wav")
    finally:
        music_audio.subproc.run = real_run

    assert out.is_file() and out.stat().st_size > 1000
    assert calls, "prepare_file FFmpeg'i subproc.run ile çağırmalı"


def test_helper_has_windows_no_window_flags():
    from muslim_studio.core import subproc

    assert subproc.CREATE_NO_WINDOW == 0x08000000
    assert subproc.STARTF_USESHOWWINDOW == 0x00000001
    assert subproc.SW_HIDE == 0
    kwargs = subproc.popen_kwargs({"stdout": None})
    assert "stdout" in kwargs                     # çağıranın anahtarları korunur
    if subproc.is_windows():                      # pragma: no cover - Windows CI
        assert kwargs["creationflags"] & subproc.CREATE_NO_WINDOW
        info = kwargs["startupinfo"]
        assert info is not None and info.dwFlags & subproc.STARTF_USESHOWWINDOW


def test_helper_runs_processes_hidden(monkeypatch):
    """Gerçek bir süreç: çıktı doğru, konsol anahtarları iletiliyor."""
    import sys

    from muslim_studio.core import subproc

    captured: dict = {}
    real_popen = subproc.subprocess.Popen

    def spy(cmd, **kwargs):
        captured.update(kwargs)
        return real_popen(cmd, **kwargs)

    # Popen seviyesinde yakala: public ``subproc.popen`` anahtarları orada üretir
    monkeypatch.setattr(subproc.subprocess, "Popen", spy)
    proc = subproc.popen([sys.executable, "-c", "print('gizli')"],
                         stdout=subproc.PIPE, text=True)
    out = proc.communicate(timeout=60)[0].strip()
    assert out == "gizli"
    assert "startupinfo" in captured               # her platformda iletilir
    if subproc.is_windows():                       # pragma: no cover - Windows
        assert captured["creationflags"] & subproc.CREATE_NO_WINDOW


@pytest.mark.parametrize("name", ["run", "popen", "check_output", "detach",
                                  "icon_for_subprocess"])
def test_helper_api_is_complete(name):
    from muslim_studio.core import subproc

    assert callable(getattr(subproc, name))


# --------------------------------------------------------------------------- #
# Windows CI: konsol penceresi denetimi
# --------------------------------------------------------------------------- #
def test_windows_ci_checks_console_windows():
    """release.yml, kurulu exe'de konsol penceresi açılmadığını doğrulamalı."""
    root = Path(__file__).resolve().parents[1]
    script = root / "tools" / "check_no_console_windows.ps1"
    assert script.is_file(), "konsol penceresi denetim betiği yok"
    text = script.read_text(encoding="utf-8")
    assert "EnumWindows" in text
    assert "IsWindowVisible" in text
    assert "CONSOLE_WINDOW_CHECK" in text

    workflow = (root / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    assert "check_no_console_windows.ps1" in workflow
    assert "--render-test" in workflow


def test_subproc_flags_are_windows_safe():
    """``popen_kwargs`` Windows işaretlerini doğru üretmeli."""
    from muslim_studio.core import subproc

    kwargs = subproc.popen_kwargs({"stdout": -1})
    if subproc.is_windows():
        assert kwargs["creationflags"] & subproc.CREATE_NO_WINDOW
        startup = kwargs.get("startupinfo")
        assert startup is not None
        assert startup.dwFlags & subproc.STARTF_USESHOWWINDOW
        assert startup.wShowWindow == subproc.SW_HIDE
    else:
        assert "startupinfo" in kwargs


# --------------------------------------------------------------------------- #
# PowerShell: konsol penceresi denetim betiği (statik denetim)
# --------------------------------------------------------------------------- #
def test_console_check_script_is_conservative():
    """Betik, gerçek ihlali *yeni* pencerelerle sınırlamalı ve hatayı ayırmalı.

    v1.2.1 regresyonu: ilk sürüm PowerShell'in kendi PID'ini hariç tutmaya
    çalışıyordu; klasik bir konsol penceresinin sahibi ``conhost.exe`` olduğu
    için bu hiçbir zaman eşleşmez. Ayrıca başlangıçta açık pencereler (runner'in
    kendi konsolu) çıkarılmıyordu → yanlış pozitif. Betik hata durumunda günlük
    yazmadan ölünce CI'da mesajsız bir hata kalıyordu.
    """
    text = (ROOT / "tools" / "check_no_console_windows.ps1").read_text(encoding="utf-8")

    # Yalnızca izleme sırasında yeni açılan pencereler sayılmalı (hwnd bazlı)
    assert "baseline" in text, "başlangıç pencereleri hariç tutulmalı"
    assert "Get-Hwnd" in text and "ContainsKey" in text
    # PID karşılaştırması konsol pencerelerinde işe yaramaz
    assert "$pidValue -eq $PID" not in text and "$pidValue -eq $proc.Id" not in text
    # Klasik konsol sahibi conhost'tur; Windows.UI.Core.CoreWindow konsol değil
    assert "Windows.UI.Core.CoreWindow" not in text
    # Çıkış kodları: PASS / gerçek ihlal / denetim yapılamadı
    for name in ("$EXIT_PASS", "$EXIT_FAIL", "$EXIT_ERROR"):
        assert name in text, f"{name} tanımlı olmalı"
    # Hata yolunda da günlük yazılmalı
    assert 'SONUC=ERROR' in text
    # System.Windows.Forms bu denetim için gerekli değil (ek bağımlılık)
    assert "System.Windows.Forms" not in text


def test_console_check_never_blocks_release():
    """Konsol penceresi denetimi bilgilendirici olmalı, sürümü engellememeli.

    v1.2.1 yayını iki kez bu adım yüzünden durdu; ikisinde de ürün değil
    *denetimin kendisi* çalışmamıştı (render testi geçmişti). Etkileşimli
    masaüstü gerektiren bir sezgi, yayın kapısı olamaz. Garanti deterministik
    testlerde: her alt süreç ``core/subproc.py`` üzerinden ve konsolsuz.
    """
    workflow = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")

    # Denetim adımında throw / ::error olmamalı
    start = workflow.index("Konsol penceresi acilmadigini dogrula")
    end = workflow.index("=== 5) Sessiz kaldirma ===")
    block = workflow[start:end]
    assert "::error" not in block, "denetim sürümü ::error ile engellememeli"
    assert "throw " not in block, "denetim throw etmemeli"
    assert "::warning" in block, "sonuç yine de görünür olmalı"
    assert "console_check.log yazilmadi" in block, "boş günlük teşhis edilmeli"

    # Gerçek tespit ile "denetim yapılamadı" birbirinden ayrılmalı
    assert "supheli_pencereler=[1-9]" in block

    # GitHub Actions pwsh adımının sonuna "exit $LASTEXITCODE" ekler; bilgilendirici
    # bir çağrının kodu sıfırlanmazsa adım yine 1 ile biter (v1.2.1: 3. kırmızı koşu).
    assert "$LASTEXITCODE = 0" in block, "bilgilendirici adım $LASTEXITCODE'u sıfırlamalı"
