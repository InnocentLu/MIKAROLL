import os
from pathlib import Path
import shutil
import subprocess
import sys
from time import monotonic


class ConversionCancelled(Exception):
    pass


def check_cancelled(stop_event):
    if stop_event is not None and stop_event.is_set():
        raise ConversionCancelled("转换已取消")


def find_tool(name):
    executable = name + ".exe" if os.name == "nt" else name
    project = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1]))
    bundled = project / "bin" / executable
    if bundled.is_file() and os.access(bundled, os.X_OK):
        return str(bundled)
    installed = shutil.which(executable)
    if installed:
        return installed
    if sys.platform == "darwin":
        for folder in ("/opt/homebrew/bin", "/usr/local/bin"):
            candidate = Path(folder) / executable
            if candidate.is_file() and os.access(candidate, os.X_OK):
                return str(candidate)
    return None


def run_command(command, stop_event=None, *, timeout=None, **kwargs):
    check_cancelled(stop_event)
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    deadline = monotonic() + timeout if timeout is not None else None
    with subprocess.Popen(
        command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, creationflags=flags, **kwargs,
    ) as process:
        try:
            while True:
                check_cancelled(stop_event)
                wait = 0.15 if stop_event is not None else timeout
                if deadline is not None:
                    remaining = deadline - monotonic()
                    if remaining <= 0:
                        raise subprocess.TimeoutExpired(command, timeout)
                    wait = remaining if wait is None else min(wait, remaining)
                try:
                    stdout, stderr = process.communicate(timeout=wait)
                except subprocess.TimeoutExpired:
                    if stop_event is None:
                        raise
                    continue
                check_cancelled(stop_event)
                return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)
        except BaseException:
            process.kill()
            process.communicate()
            raise


def require_command_success(result, name):
    if result.returncode:
        details = (result.stderr or result.stdout or b"").decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"{name} 转换失败\n{details[-1500:] or f'退出代码 {result.returncode}'}")
