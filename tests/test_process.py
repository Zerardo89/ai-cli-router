"""Test reali del modulo ai_router.process con processi innocui Python e .cmd."""

from __future__ import annotations

import io
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from ai_router.process import Invocation, resolve_executable, run_process


def test_run_process_streams_output_visible_from_external_process(tmp_path: Path) -> None:
    repo_root = Path(__file__).resolve().parent.parent
    child_script = tmp_path / "echo_child.py"
    child_script.write_text(
        "import sys\n"
        "sys.stdout.write('riga-uno\\n')\n"
        "sys.stdout.flush()\n"
        "sys.stderr.write('avviso-stderr\\n')\n"
        "sys.stderr.flush()\n",
        encoding="utf-8",
    )
    driver_code = (
        "from ai_router.process import Invocation, run_process\n"
        f"res = run_process(Invocation(argv=[{sys.executable!r}, {str(child_script)!r}]))\n"
        "assert res.returncode == 0\n"
        "assert res.started is True\n"
    )
    env = dict(os.environ)
    env["PYTHONPATH"] = str(repo_root)
    completed = subprocess.run(
        [sys.executable, "-c", driver_code],
        cwd=str(tmp_path),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
        timeout=15,
    )
    assert completed.returncode == 0
    assert "riga-uno" in completed.stdout
    assert "avviso-stderr" in completed.stderr


def test_run_process_delivers_utf8_stdin_with_special_chars_and_exit_code(
    tmp_path: Path,
) -> None:
    script = tmp_path / "stdin_echo.py"
    script.write_text(
        "import sys\n"
        "data = sys.stdin.buffer.read().decode('utf-8')\n"
        "sys.stdout.buffer.write(data.encode('utf-8'))\n"
        "sys.stdout.buffer.flush()\n"
        "sys.exit(7)\n",
        encoding="utf-8",
    )
    payload = 'Test accentato àèéìòù & | % " fine'
    result = run_process(
        Invocation(argv=[sys.executable, str(script)], stdin=payload),
        cwd=str(tmp_path),
        stream_output=False,
    )
    assert result.started is True
    assert result.timed_out is False
    assert result.returncode == 7
    assert result.stdout_tail == payload


def test_run_process_timeout_kills_child_tree(tmp_path: Path) -> None:
    marker = tmp_path / "should_not_exist.txt"
    grandchild = tmp_path / "grandchild.py"
    grandchild.write_text(
        "import time\n"
        "from pathlib import Path\n"
        "time.sleep(5.0)\n"
        f"Path({str(marker)!r}).write_text('alive', encoding='utf-8')\n",
        encoding="utf-8",
    )
    parent = tmp_path / "parent.py"
    parent.write_text(
        "import subprocess, sys, time\n"
        f"p = subprocess.Popen([sys.executable, {str(grandchild)!r}])\n"
        "sys.stdout.write('started\\n')\n"
        "sys.stdout.flush()\n"
        "time.sleep(20.0)\n",
        encoding="utf-8",
    )

    started_at = time.monotonic()
    result = run_process(
        Invocation(argv=[sys.executable, str(parent)]),
        cwd=str(tmp_path),
        timeout_seconds=1,
        stream_output=False,
    )
    elapsed = time.monotonic() - started_at

    assert result.started is True
    assert result.timed_out is True
    assert result.returncode == 124
    assert "started" in result.stdout_tail
    assert elapsed < 8.0
    time.sleep(1.5)
    assert not marker.exists()


def test_run_process_missing_executable_returns_not_started() -> None:
    result = run_process(
        Invocation(argv=["eseguibile_inesistente_ai_router_xyz"]),
        stream_output=False,
    )
    assert result.started is False
    assert result.timed_out is False
    assert result.returncode != 0


def test_run_process_ignores_broken_pipe_on_stdin(tmp_path: Path) -> None:
    script = tmp_path / "quick_exit.py"
    script.write_text("import sys\nsys.exit(0)\n", encoding="utf-8")
    large_stdin = "riga\n" * 20000
    result = run_process(
        Invocation(argv=[sys.executable, str(script)], stdin=large_stdin),
        cwd=str(tmp_path),
        stream_output=False,
    )
    assert result.started is True
    assert result.returncode == 0


@pytest.mark.skipif(sys.platform != "win32", reason="test specifico Windows .cmd")
def test_run_process_windows_cmd_in_path_with_utf8_stdin(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    py_worker = tmp_path / "cmd_worker.py"
    py_worker.write_text(
        "import sys\n"
        "text = sys.stdin.buffer.read().decode('utf-8')\n"
        "sys.stdout.buffer.write(('CMD:' + text).encode('utf-8'))\n"
        "sys.stdout.buffer.flush()\n",
        encoding="utf-8",
    )
    cmd_file = bin_dir / "fake-codex.cmd"
    cmd_file.write_text(
        f'@echo off\r\n"{sys.executable}" "{py_worker}" %*\r\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ.get('PATH', '')}")

    resolved = resolve_executable("fake-codex")
    assert resolved is not None
    assert resolved.lower().endswith("fake-codex.cmd")

    payload = 'Prompt con àèéìòù & | % " sicuro'
    result = run_process(
        Invocation(argv=["fake-codex", "exec", "-"], stdin=payload),
        cwd=str(tmp_path),
        stream_output=False,
    )
    assert result.started is True
    assert result.returncode == 0
    assert result.stdout_tail == f"CMD:{payload}"


def test_run_process_continues_draining_when_console_write_fails(tmp_path: Path) -> None:
    script = tmp_path / "big_output.py"
    script.write_text(
        "import sys\n"
        "for _ in range(2500):\n"
        "    sys.stdout.write('X' * 64 + '\\n')\n"
        "sys.stdout.write('CODA_FINALE_OK\\n')\n"
        "sys.stdout.flush()\n",
        encoding="utf-8",
    )
    closed_out = io.StringIO()
    closed_out.close()

    result = run_process(
        Invocation(argv=[sys.executable, str(script)]),
        cwd=str(tmp_path),
        timeout_seconds=15,
        stream_output=True,
        stdout_stream=closed_out,
    )
    assert result.started is True
    assert result.timed_out is False
    assert result.returncode == 0
    assert "CODA_FINALE_OK" in result.stdout_tail
