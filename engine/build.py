#!/usr/bin/env python3
"""Build the VOACAP engine and the data folder it reads."""

import argparse
import hashlib
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

VERSION = "0.7.7"
HERE = Path(__file__).resolve().parent
SOURCE = HERE / "voacapl" / "src"
# Later modules use earlier ones, so these are compiled first and in this order.
MODULES = ("voacapl_defs.for", "crun_directory.f95", "cversn.f95")
FLAGS = (
    "-O2",
    "-cpp",
    "-w",
    "-fno-backslash",
    "-ffixed-line-length-none",
    "-fno-sign-zero",
    f'-DVERSION="{VERSION}"',
)
COEFFICIENT_FILES = 14  # 12 months, and the CCIR and URSI foF2 maps


def split_command(text: str) -> list[str]:
    """Split like a shell, but keep the backslashes in Windows paths."""
    if os.name == "nt":
        return [part.strip('"') for part in shlex.split(text, posix=False)]
    return shlex.split(text)


def run(command: list[str], cwd: Path) -> None:
    done = subprocess.run(command, cwd=cwd, capture_output=True, text=True)
    if done.returncode:
        raise SystemExit(f"Failed: {command[0]} (last argument {command[-1]})\n{done.stdout}{done.stderr}")


def compile_engine(fc: list[str], target: str, work: Path, program: Path, jobs: int) -> None:
    modules = [SOURCE / "modules" / name for name in MODULES]
    others = sorted(
        path
        for path in SOURCE.rglob("*")
        if path.suffix in {".for", ".f", ".f90", ".f95"} and path not in modules
    )

    def compile_one(path: Path) -> str:
        name = f"{path.parent.name}_{path.name}.o"
        run([*fc, *FLAGS, f"-I{path.parent}", "-c", str(path), "-o", name], work)
        return name

    objects = [compile_one(path) for path in modules]
    with ThreadPoolExecutor(jobs) as pool:
        objects += pool.map(compile_one, others)
    static = ["-static"] if target == "windows" else ["-static-libgfortran", "-static-libgcc"]
    run([*fc, *objects, "-o", str(program), *static], work)


def build_data(host_fc: list[str], work: Path, data: Path) -> None:
    """Copy the data and make the binary coefficient files.

    The generators run on this computer, so they use its own compiler. Both
    targets are little-endian and use the same record layout.
    """
    shutil.copytree(HERE / "data", data)
    for text in (HERE / "coeffs").glob("*.asc"):
        shutil.copy(text, work)
    suffix = ".exe" if os.name == "nt" else ""
    for name in ("coefbinw", "fof2binw"):
        generator = work / f"{name}{suffix}"
        source = HERE / "coeffs" / f"{name}.f"
        run([*host_fc, "-w", "-ffixed-line-length-none", str(source), "-o", str(generator)], work)
        run([str(generator)], work)
    made = sorted([*work.glob("coeff??w.bin"), *work.glob("fof2*.daw")])
    if len(made) != COEFFICIENT_FILES or not all(path.stat().st_size for path in made):
        raise SystemExit(f"Expected {COEFFICIENT_FILES} coefficient files, got {len(made)}")
    (data / "coeffs").mkdir()
    for path in made:
        shutil.copy(path, data / "coeffs")

    digest = hashlib.sha256()
    for path in sorted(p for p in data.rglob("*") if p.is_file()):
        digest.update(path.relative_to(data).as_posix().encode() + b"\0")
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    (data / "engine-version.txt").write_text(f"{VERSION}-{digest.hexdigest()[:12]}\n")


def main() -> None:
    native = "windows" if os.name == "nt" else "linux"
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", choices=("linux", "windows"), default=native)
    parser.add_argument("--fc", help="Fortran compiler command for the target")
    parser.add_argument("--out", type=Path, help="output folder; replaced if it exists")
    parser.add_argument("--jobs", type=int, default=os.cpu_count() or 1)
    args = parser.parse_args()
    if args.jobs < 1:
        parser.error("--jobs must be at least 1")
    if args.target == "linux" and native == "windows":
        parser.error("the Linux engine must be built on Linux")

    cross = args.target != native
    fc = split_command(args.fc or ("x86_64-w64-mingw32-gfortran" if cross else "gfortran"))
    host_fc = ["gfortran"] if cross else fc
    for compiler in (fc[0], host_fc[0]):
        if shutil.which(compiler) is None:
            raise SystemExit(f"Fortran compiler not found: {compiler}")

    out = (args.out or HERE.parent / "build" / "engine" / args.target).resolve()
    # Only ever replace something this script made.
    if out.exists() and any(out.iterdir()) and not (out / "data" / "engine-version.txt").exists():
        raise SystemExit(f"Not an engine build, so not replaced: {out}")
    out.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        dir=out.parent, prefix=".building-", ignore_cleanup_errors=True
    ) as temporary:
        root = Path(temporary)
        for name in ("objects", "coeffs", "result"):
            (root / name).mkdir()
        program = root / "result" / ("voacapl.exe" if args.target == "windows" else "voacapl")
        compile_engine(fc, args.target, root / "objects", program, args.jobs)
        build_data(host_fc, root / "coeffs", root / "result" / "data")
        # Move the old build aside first, so a failure here cannot damage it.
        old = root / "old"
        if out.exists():
            out.rename(old)
        try:
            (root / "result").rename(out)
        except OSError:
            if old.exists():
                old.rename(out)
            raise
    print(out)


if __name__ == "__main__":
    sys.exit(main())
