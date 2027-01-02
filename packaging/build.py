"""Build RegRetriever for the system this runs on, with PyInstaller.

    python packaging/build.py app    the desktop app (needs the gui extra)
    python packaging/build.py cli    the command-line program

Run from the repository root, in an environment with RegRetriever and PyInstaller installed.
Writes one folder to dist/, and that folder as a .zip (Windows) or .tar.gz (Linux). One
folder, not one file: Qt's libraries stay separate files, as the LGPL expects.
"""

from __future__ import annotations

import platform
import shutil
import subprocess
import sys
from pathlib import Path

DIST = Path("dist")
WINDOWS = sys.platform == "win32"

# Qt modules a widgets-only app does not use.
UNUSED_QT = (
    "QtQml QtQuick QtQuickWidgets QtPdf QtPdfWidgets QtNetwork QtOpenGL QtOpenGLWidgets QtSql "
    "QtTest QtDesigner QtHelp QtUiTools QtXml QtConcurrent QtPrintSupport QtSvgWidgets"
).split()
if WINDOWS:
    UNUSED_QT.append("QtDBus")  # Linux desktops use it for the theme and the file manager

NAMES = {"app": "RegRetriever", "cli": "regretriever-cli"}


def freeze(kind: str) -> Path:
    """Run PyInstaller. Returns the folder it made."""
    args = ["--noconfirm", "--clean", "--collect-data", "regretriever"]
    args += ["--copy-metadata", "regretriever", "--collect-all", "playwright"]
    args += ["--exclude-module", "tkinter"]
    args += ["--runtime-hook", str(Path("packaging/restore_environment.py"))]
    args += ["--icon", str(Path("regretriever/gui/assets/regretriever.ico"))] if WINDOWS else []
    if kind == "app":
        args += ["--windowed", "--name", NAMES[kind]]
        for module in UNUSED_QT:
            args += ["--exclude-module", f"PySide6.{module}"]
        script = "packaging/launcher.py"
    else:
        args += ["--console", "--name", "regretriever", "--exclude-module", "PySide6"]
        args += ["--distpath", str(DIST / "cli")]
        script = "packaging/launcher_cli.py"
    subprocess.run([sys.executable, "-m", "PyInstaller", *args, script], check=True)
    if kind == "app":
        return DIST / NAMES[kind]
    made, folder = DIST / "cli" / "regretriever", DIST / NAMES[kind]
    if folder.exists():
        shutil.rmtree(folder)
    made.rename(folder)
    return folder


def finish(kind: str, folder: Path) -> None:
    """Drop what the app does not need, and add the license notices."""
    shutil.copy("LICENSE", folder / "LICENSE.txt")
    if kind == "cli":
        return
    qt = folder / "_internal" / "PySide6"
    (qt / "opengl32sw.dll").unlink(missing_ok=True)  # Qt's software OpenGL fallback, 20 MB
    for translations in (qt / "translations", qt / "Qt" / "translations"):
        shutil.rmtree(translations, ignore_errors=True)
    if not WINDOWS:
        # The GTK look for Qt's own dialogs. Its GTK would clash with the desktop's.
        (qt / "Qt/plugins/platformthemes/libqgtk3.so").unlink(missing_ok=True)
        for name in ("libgtk-3.so.0", "libgdk-3.so.0"):
            (folder / "_internal" / name).unlink(missing_ok=True)
    import PySide6

    notice = Path("packaging/THIRD-PARTY-NOTICES.txt").read_text(encoding="utf-8")
    (folder / "THIRD-PARTY-NOTICES.txt").write_text(
        f"{notice}\nQt version: PySide6 {PySide6.__version__}\n", encoding="utf-8"
    )
    shutil.copytree("packaging/licenses", folder / "licenses", dirs_exist_ok=True)
    if not WINDOWS:
        shutil.copy("regretriever/gui/assets/logo.png", folder / "regretriever.png")


def pack(kind: str, folder: Path) -> Path:
    system = "windows" if WINDOWS else f"{platform.system().lower()}-{platform.machine()}"
    base = DIST / f"{NAMES[kind]}-{system}"
    made = shutil.make_archive(str(base), "zip" if WINDOWS else "gztar", DIST, folder.name)
    return Path(made)


def main() -> None:
    if len(sys.argv) != 2 or sys.argv[1] not in NAMES:
        sys.exit("usage: python packaging/build.py app|cli")
    kind = sys.argv[1]
    folder = freeze(kind)
    finish(kind, folder)
    archive = pack(kind, folder)
    print(f"Built {archive} ({archive.stat().st_size / 1e6:.0f} MB)")


if __name__ == "__main__":
    main()
