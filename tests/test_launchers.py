"""Validate launch contracts without installing packages or starting the real UI."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PS1 = ROOT / "install-windows.ps1"
CMD = ROOT / "launch-windows.cmd"
MAC = ROOT / "launch-mac.command"


def test_install_is_locked_scoped_and_opt_in():
    script = PS1.read_text(encoding="utf-8-sig")
    assert PS1.read_bytes().startswith(b"\xef\xbb\xbf")  # Windows PowerShell 5.1
    assert "sync --locked --python 3.12 --managed-python" in script
    assert "Push-Location -LiteralPath $PSScriptRoot" in script
    assert "$env:UV_PROJECT_ENVIRONMENT = Join-Path $PSScriptRoot '.venv'" in script
    assert "$env:UV_PROJECT_ENVIRONMENT = $previousEnvironment" in script
    assert script.index("if ($WithSpeech)") < script.index("speech_model.py")
    assert "speech_model.py' --check" in script
    assert script.index("if ($DesktopShortcut)") < script.index("CreateShortcut(")
    assert "Test-Path -LiteralPath $linkPath" in script
    for forbidden in (
        "set-executionpolicy",
        "bypass",
        "runas",
        "invoke-expression",
        "invoke-webrequest",
        "unblock-file",
        "remove-item",
    ):
        assert forbidden not in script.lower()


def test_windows_starts_existing_environment():
    command = CMD.read_text(encoding="ascii")
    assert 'pushd "%~dp0"' in command
    assert '".venv\\Scripts\\python.exe" -m arknights_tutor' in command
    assert "exit /b %result%" in command
    assert "DisableDelayedExpansion" in command
    assert "uv sync" not in command and "speech_model" not in command
    assert "import main" in (ROOT / "arknights_tutor" / "__main__.py").read_text(
        encoding="utf-8"
    )


@pytest.mark.skipif(os.name == "nt", reason="Tests a POSIX Finder launcher")
def test_mac_launcher_resolves_own_directory_and_propagates_failure(tmp_path):
    root = tmp_path / "副官 项目 (试用)"
    root.mkdir()
    launcher = root / MAC.name
    shutil.copy2(MAC, launcher)
    subprocess.run(["/bin/bash", "-n", str(launcher)], check=True)
    # ZIP extraction may lose the mode bit. Invoking with bash also tests the documented fallback.
    missing = subprocess.run(
        ["/bin/bash", str(launcher)],
        check=False,
        cwd=tmp_path,
        capture_output=True,
        timeout=5,
    )
    assert missing.returncode != 0 and b"uv sync --locked" in missing.stderr
    assert not (root / ".venv").exists()
    test_python = root / ".venv" / "bin" / "python"
    test_python.parent.mkdir(parents=True)
    test_python.write_text("""#!/bin/bash
[ -z "$PYTHONPATH" ] && [ -z "$PYTHONHOME" ] && [ "$PYTHONNOUSERSITE" = 1 ] || exit 3
[ "$#" = 2 ] && [ "$1" = -m ] && [ "$2" = arknights_tutor ] || exit 4
pwd -P
exit 17
""")
    test_python.chmod(0o700)
    launcher.chmod(0o700)
    probe = subprocess.run(
        [str(launcher)],
        check=False,
        cwd=tmp_path,
        capture_output=True,
        env={**os.environ, "PYTHONPATH": "ignore", "PYTHONHOME": "ignore"},
        timeout=5,
    )
    assert probe.returncode == 17
    assert Path(probe.stdout.decode().strip()) == root.resolve()


@pytest.mark.skipif(
    not (shutil.which("pwsh") or shutil.which("powershell.exe")),
    reason="Native PowerShell parser unavailable",
)
def test_powershell_parses_without_executing():
    code = """
    $parseErrors = $null
    $tokens = $null
    $null = [System.Management.Automation.Language.Parser]::ParseFile(
        $env:TUTOR_TEST_INSTALLER, [ref]$tokens, [ref]$parseErrors)
    if ($parseErrors.Count -gt 0) { $parseErrors; exit 1 }
    """
    subprocess.run(
        [
            shutil.which("pwsh") or shutil.which("powershell.exe"),
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            code,
        ],
        check=True,
        timeout=15,
        env={**os.environ, "TUTOR_TEST_INSTALLER": str(PS1)},
    )
