#!/usr/bin/env python3
"""Make the installers from dist/hf-predictor, which build_package.py made.

    python packaging/build_installers.py

On Windows this needs Inno Setup 6. On Linux it needs dpkg-deb, and fetches the
AppImage tools once, in fixed versions with known checksums.
"""

import hashlib
import os
import shutil
import subprocess
import sys
import tomllib
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / "dist" / "hf-predictor"
WORK = ROOT / "build" / "installers"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]
TOOLS = {
    "appimagetool": (
        "https://github.com/AppImage/appimagetool/releases/download/1.9.1/"
        "appimagetool-x86_64.AppImage",
        "ed4ce84f0d9caff66f50bcca6ff6f35aae54ce8135408b3fa33abfc3cb384eb0",
    ),
    "runtime": (
        "https://github.com/AppImage/type2-runtime/releases/download/20251108/runtime-x86_64",
        "2fca8b443c92510f1483a883f60061ad09b46b978b2631c807cd873a47ec260d",
    ),
}
# What the package leaves to the system: graphics drivers, screen and fonts.
DEPENDS = (
    "libc6 (>= 2.39)",
    "libdrm2",
    "libegl1",
    "libfontconfig1",
    "libgl1",
    "libopengl0",
    "libwayland-client0",
    "libwayland-cursor0",
    "libwayland-egl1",
    "libx11-6",
    "libxcb1",
    "xkb-data",
)


def windows() -> None:
    compiler = shutil.which("iscc") or next(
        (
            str(path)
            for base in ("ProgramFiles(x86)", "ProgramFiles")
            if (path := Path(os.environ.get(base, "")) / "Inno Setup 6" / "ISCC.exe").is_file()
        ),
        None,
    )
    if compiler is None:
        sys.exit("Inno Setup 6 is missing")
    script = ROOT / "packaging" / "windows.iss"
    subprocess.run([compiler, "/Qp", f"/DVersion={VERSION}", str(script)], check=True)


def tree(target: Path) -> None:
    """The files as they lie in a Linux system."""
    shutil.rmtree(target, ignore_errors=True)
    shutil.copytree(PACKAGE, target / "usr/lib/hf-predictor", symlinks=True)
    for source, place in (
        (ROOT / "packaging/linux.desktop", "usr/share/applications/hf-predictor.desktop"),
        (
            ROOT / "src/hfpredictor/data/icon.png",
            "usr/share/icons/hicolor/256x256/apps/hf-predictor.png",
        ),
    ):
        (target / place).parent.mkdir(parents=True)
        shutil.copyfile(source, target / place)


def readable(root: Path) -> None:
    """Whatever the builder's own settings are, everybody may read the files."""
    for path in [root, *root.rglob("*")]:
        if not path.is_symlink():
            path.chmod(0o755 if path.is_dir() or os.access(path, os.X_OK) else 0o644)


def deb() -> Path:
    root = WORK / "deb"
    tree(root)
    (root / "usr/bin").mkdir()
    (root / "usr/bin/hf-predictor").symlink_to("../lib/hf-predictor/hf-predictor")
    notices = root / "usr/share/doc/hf-predictor"
    notices.mkdir(parents=True)
    notices.joinpath("copyright").write_text(
        "HF Predictor is free software under the GNU General Public License, version 3.\n"
        "Its text: /usr/share/common-licenses/GPL-3\n"
        "Parts by others: THIRD-PARTY.txt and ENGINE-SOURCE.txt in /usr/lib/hf-predictor\n",
        encoding="utf-8",
    )
    files = [path for path in root.rglob("*") if path.is_file() and not path.is_symlink()]
    size = sum(path.stat().st_size for path in files) // 1024
    control = root / "DEBIAN" / "control"
    control.parent.mkdir()
    control.write_text(
        "Package: hf-predictor\n"
        f"Version: {VERSION}\n"
        "Architecture: amd64\n"
        "Maintainer: garyPenhook <garyPenhook@users.noreply.github.com>\n"
        f"Installed-Size: {size}\n"
        f"Depends: {', '.join(DEPENDS)}\n"
        "Section: hamradio\n"
        "Priority: optional\n"
        "Homepage: https://github.com/garyPenhook/HF_Predictor\n"
        "Description: shortwave propagation prediction with VOACAP\n"
        " Shows when and where shortwave radio paths open, for hams and shortwave\n"
        " listeners: bands by hour, coverage maps, and groups of paths.\n",
        encoding="utf-8",
    )
    readable(root)
    result = ROOT / "dist" / f"hf-predictor_{VERSION}_amd64.deb"
    subprocess.run(["dpkg-deb", "--root-owner-group", "--build", root, result], check=True)
    return result


def tool(name: str) -> Path:
    """A downloaded tool, used only if it is exactly the expected file."""
    url, checksum = TOOLS[name]
    path = WORK / "tools" / f"{name}-{checksum[:12]}"
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(url, timeout=60) as reply:
            path.write_bytes(reply.read())
    if hashlib.sha256(path.read_bytes()).hexdigest() != checksum:
        path.unlink()
        sys.exit(f"{url} is not the expected file")
    path.chmod(0o755)
    return path


def appimage() -> Path:
    root = WORK / "HF-Predictor.AppDir"
    tree(root)
    start = root / "AppRun"
    start.write_text(
        '#!/bin/sh\nexec "$(dirname "$(readlink -f "$0")")'
        '/usr/lib/hf-predictor/hf-predictor" "$@"\n',
        encoding="utf-8",
    )
    start.chmod(0o755)
    shutil.copy(root / "usr/share/applications/hf-predictor.desktop", root)
    shutil.copy(root / "usr/share/icons/hicolor/256x256/apps/hf-predictor.png", root)
    (root / ".DirIcon").symlink_to("hf-predictor.png")
    shutil.copy(ROOT / "packaging/APPIMAGE-RUNTIME-LICENSE.txt", root / "usr/lib/hf-predictor")
    readable(root)
    result = ROOT / "dist" / f"HF-Predictor-{VERSION}-x86_64.AppImage"
    subprocess.run(
        [tool("appimagetool"), "--no-appstream", "--runtime-file", tool("runtime"), root, result],
        check=True,
        env=os.environ | {"ARCH": "x86_64", "APPIMAGE_EXTRACT_AND_RUN": "1"},
    )
    return result


def main() -> None:
    if not PACKAGE.is_dir():
        sys.exit("Run packaging/build_package.py first")
    if os.name == "nt":
        windows()
    else:
        for result in (deb(), appimage()):
            print(f"{result}: {result.stat().st_size / 1e6:.0f} MB")


if __name__ == "__main__":
    main()
