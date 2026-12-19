"""Avvio sicuro e streaming dei sottoprocessi per le CLI AI."""

from __future__ import annotations

import codecs
import contextlib
import os
import shutil
import signal
import subprocess
import sys
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from typing import IO, TextIO

WINDOWS_CREATE_NO_WINDOW: int = int(getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000))
DEFAULT_TIMEOUT_SECONDS: int = 3600
DEFAULT_TAIL_BYTES: int = 8192
TIMEOUT_EXIT_CODE: int = 124
INTERRUPT_EXIT_CODE: int = 130


@dataclass(frozen=True)
class Invocation:
    """Comando immutabile pronto per essere eseguito dal modulo process."""

    argv: list[str]
    stdin: str | None = None


@dataclass(frozen=True)
class ProcessResult:
    """Esito dell'esecuzione di un sottoprocesso."""

    returncode: int
    started: bool
    timed_out: bool
    stdout_tail: str
    stderr_tail: str
    interrupted: bool = False


def resolve_executable(executable: str) -> str | None:
    """Risolve il percorso completo dell'eseguibile tramite PATH."""
    if not executable.strip():
        return None
    return shutil.which(executable)


def _write_text_safe(stream: TextIO, text: str) -> None:
    """Scrive su uno stream testuale evitando errori se la console non è UTF-8."""
    if not text:
        return
    try:
        stream.write(text)
    except UnicodeEncodeError:
        encoding = getattr(stream, "encoding", None) or "ascii"
        safe_text = text.encode(encoding, errors="replace").decode(encoding, errors="replace")
        stream.write(safe_text)
    stream.flush()


def _read_chunk(stream: IO[bytes], size: int = 4096) -> bytes:
    """Legge immediatamente i byte disponibili senza attendere il riempimento del buffer."""
    read1 = getattr(stream, "read1", None)
    if callable(read1):
        chunk = read1(size)
        return bytes(chunk) if isinstance(chunk, (bytes, bytearray)) else b""
    return stream.read(size)


def _pump_stream(
    pipe: IO[bytes] | None,
    target: TextIO | None,
    tail_buffer: bytearray,
    tail_limit: int,
    *,
    forward: bool,
) -> None:
    """Inoltra l'output mentre viene prodotto e conserva gli ultimi `tail_limit` byte."""
    if pipe is None:
        return
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    forwarding = forward and target is not None
    try:
        while True:
            chunk = _read_chunk(pipe, 4096)
            if not chunk:
                break
            tail_buffer.extend(chunk)
            if len(tail_buffer) > tail_limit:
                del tail_buffer[:-tail_limit]
            if forwarding and target is not None:
                text = decoder.decode(chunk, final=False)
                try:
                    _write_text_safe(target, text)
                except (OSError, ValueError):
                    forwarding = False
        if forwarding and target is not None:
            trailing = decoder.decode(b"", final=True)
            with contextlib.suppress(OSError, ValueError):
                _write_text_safe(target, trailing)
    finally:
        with contextlib.suppress(OSError):
            pipe.close()


def _write_stdin(pipe: IO[bytes] | None, content: str) -> None:
    """Scrive `content` in UTF-8 su stdin e chiude la pipe ignorando BrokenPipeError."""
    if pipe is None:
        return
    try:
        pipe.write(content.encode("utf-8"))
        pipe.flush()
    except (BrokenPipeError, OSError):
        pass
    finally:
        with contextlib.suppress(OSError):
            pipe.close()


def terminate_process_tree(pid: int) -> None:
    """Termina l'intero albero di processi avviato dal pid indicato."""
    if pid <= 0:
        return
    if sys.platform == "win32":
        taskkill = shutil.which("taskkill") or "taskkill"
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(
                [taskkill, "/PID", str(pid), "/T", "/F"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=False,
                timeout=10,
                creationflags=WINDOWS_CREATE_NO_WINDOW,
            )
        return

    try:
        os.killpg(pid, signal.SIGTERM)
    except OSError:
        with contextlib.suppress(OSError):
            os.kill(pid, signal.SIGKILL)


def run_process(
    invocation: Invocation,
    *,
    cwd: str = ".",
    extra_env: Mapping[str, str] | None = None,
    timeout_seconds: int = DEFAULT_TIMEOUT_SECONDS,
    stream_output: bool = True,
    stdout_stream: TextIO | None = None,
    stderr_stream: TextIO | None = None,
    tail_bytes: int = DEFAULT_TAIL_BYTES,
) -> ProcessResult:
    """Esegue un Invocation in streaming conservando la coda di stdout e stderr."""
    if not invocation.argv:
        raise ValueError("Invocation.argv non può essere vuoto.")

    resolved_exe = resolve_executable(invocation.argv[0])
    if resolved_exe is None:
        err_msg = f"Eseguibile '{invocation.argv[0]}' non trovato nel PATH."
        if stream_output:
            _write_text_safe(stderr_stream or sys.stderr, f"Errore: {err_msg}\n")
        return ProcessResult(
            returncode=127,
            started=False,
            timed_out=False,
            stdout_tail="",
            stderr_tail=err_msg,
        )

    cmd = [resolved_exe, *invocation.argv[1:]]
    env = dict(os.environ)
    if extra_env:
        env.update(extra_env)

    out_target = stdout_stream if stdout_stream is not None else sys.stdout
    err_target = stderr_stream if stderr_stream is not None else sys.stderr
    stdin_mode = subprocess.DEVNULL if invocation.stdin is None else subprocess.PIPE

    try:
        if sys.platform == "win32":
            proc = subprocess.Popen(
                cmd,
                cwd=cwd,
                env=env,
                stdin=stdin_mode,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=WINDOWS_CREATE_NO_WINDOW,
            )
        else:
            proc = subprocess.Popen(
                cmd,
                cwd=cwd,
                env=env,
                stdin=stdin_mode,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                start_new_session=True,
            )
    except OSError as exc:
        err_msg = f"Impossibile avviare '{resolved_exe}': {exc}"
        if stream_output:
            _write_text_safe(err_target, f"Errore: {err_msg}\n")
        return ProcessResult(
            returncode=1,
            started=False,
            timed_out=False,
            stdout_tail="",
            stderr_tail=err_msg,
        )

    stdout_buf = bytearray()
    stderr_buf = bytearray()

    t_out = threading.Thread(
        target=_pump_stream,
        args=(proc.stdout, out_target, stdout_buf, tail_bytes),
        kwargs={"forward": stream_output},
        daemon=True,
    )
    t_err = threading.Thread(
        target=_pump_stream,
        args=(proc.stderr, err_target, stderr_buf, tail_bytes),
        kwargs={"forward": stream_output},
        daemon=True,
    )
    t_out.start()
    t_err.start()

    t_in: threading.Thread | None = None
    if invocation.stdin is not None:
        t_in = threading.Thread(
            target=_write_stdin,
            args=(proc.stdin, invocation.stdin),
            daemon=True,
        )
        t_in.start()

    effective_timeout = None if timeout_seconds <= 0 else float(timeout_seconds)
    timed_out = False
    interrupted = False
    returncode = 0

    try:
        returncode = int(proc.wait(timeout=effective_timeout))
    except subprocess.TimeoutExpired:
        timed_out = True
        returncode = TIMEOUT_EXIT_CODE
        terminate_process_tree(proc.pid)
        with contextlib.suppress(subprocess.TimeoutExpired, OSError):
            proc.wait(timeout=5)
        if stream_output:
            _write_text_safe(
                err_target,
                f"\nErrore: processo interrotto dopo timeout di {timeout_seconds} secondi.\n",
            )
    except KeyboardInterrupt:
        interrupted = True
        returncode = INTERRUPT_EXIT_CODE
        terminate_process_tree(proc.pid)
        with contextlib.suppress(subprocess.TimeoutExpired, OSError):
            proc.wait(timeout=5)
        if stream_output:
            _write_text_safe(err_target, "\nEsecuzione interrotta dall'utente (Ctrl+C).\n")
    finally:
        if t_in is not None:
            t_in.join(timeout=2)
        t_out.join(timeout=2)
        t_err.join(timeout=2)

    return ProcessResult(
        returncode=returncode,
        started=True,
        timed_out=timed_out,
        stdout_tail=bytes(stdout_buf).decode("utf-8", errors="replace"),
        stderr_tail=bytes(stderr_buf).decode("utf-8", errors="replace"),
        interrupted=interrupted,
    )
