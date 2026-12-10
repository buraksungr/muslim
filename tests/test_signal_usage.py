"""Statik koruma: Qt sinyalleri **çağrılmamalı**, yayınlanmalı (``.emit()``).

Kullanıcı hatası (v1.3.0):
    ``lambda *_: self.request_music_use()``
→ ``TypeError: native Qt signal instance 'request_music_use' is not callable``

Bu test AST ile, sınıf gövdesinde ``= Signal(...)`` olarak tanımlanmış her
özniteliği bulur ve o özniteliğin **doğrudan çağrıldığı** (``.emit/.connect/
.disconnect`` dışında bir çağrı) yerleri raporlar.
"""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "muslim_studio"
ALLOWED_ATTRS = {"emit", "connect", "disconnect", "blockSignals", "receivers"}


def _is_signal_assignment(node: ast.stmt) -> str | None:
    """``name = Signal(...)`` / ``name: Signal = Signal()`` → ad."""
    if isinstance(node, ast.Assign):
        targets = node.targets
        value = node.value
    elif isinstance(node, ast.AnnAssign) and node.value is not None:
        targets = [node.target]
        value = node.value
    else:
        return None
    call = value.func if isinstance(value, ast.Call) else None
    if call is None:
        return None
    name = call.id if isinstance(call, ast.Name) else getattr(call, "attr", "")
    if "Signal" not in str(name):
        return None
    for target in targets:
        if isinstance(target, ast.Name):
            return target.id
    return None


def _signal_names(tree: ast.Module) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for statement in node.body:
                found = _is_signal_assignment(statement)
                if found:
                    names.add(found)
    return names


def _called_directly(node: ast.expr, names: set[str]) -> bool:
    """``self.<signal>(...)`` — yayınlama değil, çağırma mı?"""
    if not isinstance(node, ast.Call):
        return False
    func = node.func
    if not isinstance(func, ast.Attribute):
        return False
    if func.attr not in names:
        return False
    return func.attr not in ALLOWED_ATTRS


def scan_file(path: Path) -> list[tuple[int, str, str]]:
    """(satır, sinyal adı, kaynak parçası) listesi — boşsa dosya temiz."""
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(path))
    names = _signal_names(tree)
    if not names:
        return []
    problems: list[tuple[int, str, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and _called_directly(node, names):
            snippet = ast.get_source_segment(source, node) or ""
            problems.append((node.lineno, node.func.attr, snippet))
    return problems


def test_no_signal_is_called_like_a_function():
    problems: list[str] = []
    for path in sorted(ROOT.rglob("*.py")):
        for line, name, snippet in scan_file(path):
            problems.append(f"{path.relative_to(ROOT.parent)}:{line}: {name}() → {snippet}")
    assert not problems, ("Qt sinyali fonksiyon gibi çağrılmış; .emit() kullanın:\n"
                          + "\n".join(problems))


def test_scanner_detects_known_bug_shape():
    """Tarayıcı, gerçek hatayı yakalayabiliyor mu (kendi kendini test eder)."""
    sample = '''
from PySide6.QtCore import Signal


class Panel:
    request_music_use = Signal()

    def wire(self):
        self.search.clicked.connect(lambda *_: self.request_music_use())
'''
    tree = ast.parse(sample)
    names = _signal_names(tree)
    assert names == {"request_music_use"}
    hits = [node for node in ast.walk(tree) if _called_directly(node, names)]
    assert len(hits) == 1, "hatalı desen yakalanmalıydı"


def test_scanner_allows_emit_and_connect():
    sample = '''
from PySide6.QtCore import Signal


class Panel:
    changed = Signal()

    def wire(self, other):
        self.changed.emit()
        self.changed.connect(other)
        self.changed.disconnect()
'''
    tree = ast.parse(sample)
    names = _signal_names(tree)
    hits = [node for node in ast.walk(tree) if _called_directly(node, names)]
    assert hits == [], "emit/connect/disconnect yanlış işaretlendi"
