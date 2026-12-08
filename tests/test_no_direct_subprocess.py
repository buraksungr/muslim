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
