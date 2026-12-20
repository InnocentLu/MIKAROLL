"""Build the native app's CLI worker, independently of the legacy Tk spec."""
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]


def freeze(destination):
    if sys.platform != "darwin" or os.uname().machine != "arm64":
        raise SystemExit("Build on an Apple Silicon Mac.")
    out = destination.resolve()
    out.mkdir(parents=True, exist_ok=False)
    command = [
        sys.executable, "-m", "PyInstaller", "--onedir", "--noupx", "--console",
        "--target-architecture", "arm64", "--name", "MikaRollWorker",
        "--paths", str(ROOT), "--specpath", str(out), "--workpath", str(out / "work"),
        "--distpath", str(out / "dist"), "--collect-data", "latex2mathml",
        "--copy-metadata", "markdown", "--collect-submodules", "markdown.extensions",
        "--collect-submodules", "pygments.lexers", "--hidden-import", "pyexpat",
        "--hidden-import", "xml.parsers.expat",
    ]
    for name in ("tkinter", "customtkinter", "PyQt5", "PyQt6", "PySide2", "PySide6",
                 "pytest", "matplotlib", "scipy", "pandas", "IPython", "notebook",
                 "setuptools", "pip", "torch", "wx", "xhtml2pdf", "imageio_ffmpeg",
                 "readline", "curses", "_curses", "pdf2docx", "cv2", "numpy",
                 "pillow_heif", "_pillow_heif", "pillow_avif"):
        command.extend(["--exclude-module", name])
    command.append(str(ROOT / "native-macos/engine_worker.py"))
    subprocess.run(command, cwd=ROOT, check=True,
                   env={**os.environ, "PYINSTALLER_CONFIG_DIR": str(out / "cache"),
                        "PYTHONDONTWRITEBYTECODE": "1"})


if __name__ == "__main__":
    freeze(Path(sys.argv[1]))
