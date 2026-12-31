#!/usr/bin/env python3
"""Make a folder with the program that runs without Python or Fortran.

    python packaging/build_package.py [--test] [--archive]

Needs the engine (engine/build.py), PySide6 and PyInstaller. The result is
dist/hf-predictor, and with --archive also one file of it. --test starts the packaged program
from a copy in another folder and checks that it predicts a path.
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"
ENGINE = ROOT / "build" / "engine" / ("windows" if WINDOWS else "linux")
PROGRAM = "hf-predictor.exe" if WINDOWS else "hf-predictor"
UNUSED = ("numpy", "tkinter", "PIL._avif", "PIL._webp", "PIL._imagingcms", "PIL._imagingtk")
DATA = [
    file
    for kind in ("*.json", "*.md", "*.png")
    for file in sorted((ROOT / "src" / "hfpredictor" / "data").glob(kind))
]


def build() -> Path:
    if not ENGINE.is_dir():
        sys.exit(f"Build the engine first: {ENGINE} is missing")
    subprocess.run(
        [
            sys.executable, "-m", "PyInstaller", "--noconfirm", "--clean", "--windowed",
            "--name", "hf-predictor",
            "--icon", str(ROOT / "packaging" / "icon.ico"),
            "--paths", str(ROOT / "src"),
            # Pillow offers these; saving a GIF needs none of them.
            *(f"--exclude-module={name}" for name in UNUSED),
            *(f"--add-data={file}{os.pathsep}hfpredictor/data" for file in DATA),
            "--distpath", str(ROOT / "dist"),
            "--workpath", str(ROOT / "build" / "pyinstaller"),
            "--specpath", str(ROOT / "build" / "pyinstaller"),
            str(ROOT / "src" / "hfpredictor" / "__main__.py"),
        ],
        check=True,
    )  # fmt: skip
    package = ROOT / "dist" / "hf-predictor"
    # Copied afterwards, so PyInstaller does not change the engine program.
    shutil.copytree(ENGINE, package / "_internal" / "engine")
    shutil.copy(ROOT / "LICENSE", package / "LICENSE.txt")
    shutil.copy(ROOT / "engine" / "SOURCE.md", package / "ENGINE-SOURCE.txt")
    shutil.copy(ROOT / "packaging" / "THIRD-PARTY.txt", package)
    return package


def test(package: Path) -> None:
    cursor = package / "_internal" / "libxcb-cursor.so.0"
    if not WINDOWS and not cursor.exists():
        sys.exit("The package lacks libxcb-cursor, so it would not start on X11")
    with tempfile.TemporaryDirectory() as folder:
        # A space and an accent, as in many user names.
        copy = Path(folder) / "Test Käyttäjä" / "hf-predictor"
        shutil.copytree(package, copy, symlinks=True)
        out = Path(folder) / "Test Käyttäjä" / "out"
        done = subprocess.run([copy / PROGRAM, "--self-test", out], cwd=folder, timeout=120)
        result = out / "result.txt"
        text = result.read_text(encoding="utf-8") if result.exists() else "no result"
        print(f"Self-test of the package: {text}")
        if done.returncode != 0 or text != "passed":
            sys.exit(f"The package does not work (code {done.returncode})")
        for picture in out.glob("*.png"):
            shutil.copy(picture, ROOT / "dist")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--test", action="store_true")
    parser.add_argument("--archive", action="store_true")
    args = parser.parse_args()
    package = build()
    if args.test:
        test(package)
    if not args.archive:
        return
    system = "windows" if WINDOWS else "linux"
    archive = shutil.make_archive(
        str(ROOT / "dist" / f"hf-predictor-{system}"),
        "zip" if WINDOWS else "gztar",
        package.parent,
        package.name,
    )
    print(f"{archive}: {Path(archive).stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
