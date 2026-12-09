"""CI ad denetimi: tanımsız ad (F821) ve yeniden tanım (F811) build'i kırmalı."""
from __future__ import annotations

import subprocess
import sys
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "tools" / "lint_names.py"


def _run() -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(TOOL)], cwd=ROOT,
                          capture_output=True, text=True)


def test_lint_tool_exists():
    assert TOOL.is_file()


def test_repository_is_clean():
    """Depo şu an tanımsız ad içermiyor (CI bu adımda kırılmamalı)."""
    proc = _run()
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "tanımsız ad yok" in proc.stdout


def test_gate_detects_undefined_name():
    probe = ROOT / "muslim_studio" / "_f821_probe.py"
    try:
        probe.write_text("def f():\n    return boyle_bir_ad_yok\n")
        proc = _run()
        assert proc.returncode == 1, "tanımsız ad build'i kırmalı"
        assert "undefined name" in proc.stdout
    finally:
        probe.unlink(missing_ok=True)


def test_gate_detects_redefinition():
    probe = ROOT / "muslim_studio" / "_f811_probe.py"
    try:
        probe.write_text(textwrap.dedent('''
            def tekrar():
                pass

            def tekrar():
                pass
        '''))
        proc = _run()
        assert proc.returncode == 1, "yeniden tanım build'i kırmalı"
        assert "redefinition" in proc.stdout
    finally:
        probe.unlink(missing_ok=True)


def test_style_warnings_do_not_fail_build():
    """Kullanılmayan import gibi stil uyarıları build'i kırmamalı."""
    probe = ROOT / "muslim_studio" / "_style_probe.py"
    try:
        probe.write_text("import json  # kullanılmıyor\n")
        proc = _run()
        assert proc.returncode == 0, proc.stdout + proc.stderr
    finally:
        probe.unlink(missing_ok=True)
