"""Tests with the real engines. Build them first with engine/build.py."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from engine.compare import assert_same_map, differences
from hfpredictor.engine.runner import (
    EngineFailed,
    EngineInstall,
    EngineJob,
    EngineRunner,
    IncompleteOutput,
    RunKind,
)

ROOT = Path(__file__).resolve().parents[2]
REFERENCE = Path(__file__).with_name("reference")
CIRCUIT = (REFERENCE / "upstream-circuit.dat").read_text(encoding="ascii")
MISSING_ANTENNA = CIRCUIT.replace("sample.00", "sample.zz")
MAP_ROWS = 31 * 31


@pytest.fixture(scope="session")
def wine():
    if sys.platform == "win32":
        yield ()
        return
    if shutil.which("wine") is None:
        pytest.skip("Wine is not installed")
    with pytest.MonkeyPatch.context() as patch:
        # A private prefix, so the user's own Wine setup is never touched.
        prefix = ROOT / "build" / "wine"
        prefix.mkdir(parents=True, exist_ok=True)
        patch.setenv("WINEPREFIX", str(prefix))
        patch.setenv("WINEDEBUG", "-all")
        patch.setenv("WINEDLLOVERRIDES", "mscoree=;mshtml=")
        patch.delenv("DISPLAY", raising=False)
        patch.delenv("WAYLAND_DISPLAY", raising=False)
        # Wine updates an existing prefix by itself when its version changes.
        if not (prefix / "system.reg").exists():
            subprocess.run(["wineboot", "-i"], check=True, capture_output=True, timeout=120)
        # Keep Wine's server up between runs; starting it each time is slow. It
        # ends by itself: another test run may be using it when this one is done.
        subprocess.run(["wineserver", "-p20"], timeout=30)
        yield ("wine",)


@pytest.fixture(scope="session", params=["linux", "windows"])
def install(request, tmp_path_factory):
    target = request.param
    if target == "linux" and sys.platform == "win32":
        pytest.skip("The Linux engine does not run on Windows")
    built = ROOT / "build" / "engine" / target
    program = built / ("voacapl.exe" if target == "windows" else "voacapl")
    if not program.exists():
        pytest.skip(f"No {target} engine; run engine/build.py --target {target}")
    launcher = request.getfixturevalue("wine") if target == "windows" else ()
    # Locked, to prove that no run writes to the shared data.
    data = tmp_path_factory.mktemp(target) / "data"
    shutil.copytree(built / "data", data)
    for path in [*data.rglob("*"), data]:
        path.chmod(0o555 if path.is_dir() else 0o444)
    return EngineInstall(program, data, launcher)


@pytest.fixture
def engine(install, tmp_path):
    return EngineRunner(install, tmp_path / "jobs", timeout=60)


def check_circuit(outputs):
    if "*****END OF RUN*****" not in outputs[0]:
        raise IncompleteOutput("no end of run")


def check_maps(outputs):
    for text in outputs:
        # A build line, a title and a heading come before the points.
        if len(text.splitlines()) != MAP_ROWS + 3:
            raise IncompleteOutput("points are missing")


def run_directly(install, folder, data, **options):
    """Run the engine without the runner's protection."""
    return subprocess.run(
        [*install.launcher, str(install.executable), "-s", "--run-dir=.", str(data)],
        cwd=folder,
        capture_output=True,
        timeout=30,
        **options,
    )


def relative_data(install, folder):
    return Path(os.path.relpath(install.data, folder)).as_posix()


def test_circuit_matches_references(engine):
    (result,) = engine.run(EngineJob(RunKind.CIRCUIT, CIRCUIT, check_circuit))
    assert differences((REFERENCE / "circuit.out").read_text(), result) == (0, 0)
    rows, largest = differences((REFERENCE / "upstream-circuit.out").read_text(), result)
    assert rows <= 2
    assert largest <= 0.1 + 1e-9


@pytest.mark.parametrize(
    "kind, name", [(RunKind.AREA, "heard-map"), (RunKind.AREA_INVERSE, "hear-map")]
)
def test_map_matches_reference(engine, kind, name):
    deck = (REFERENCE / f"{name}.voa").read_text(encoding="ascii")
    (result,) = engine.run(EngineJob(kind, deck, check_maps))
    assert_same_map((REFERENCE / f"{name}.out").read_text(), result)


def test_nine_maps_in_one_run(engine):
    """Behaviour 6: nine settings is the most that both builds accept."""

    def nine(line):
        label, values = line.split(":")
        return f"{label}:{values[:7] * 9}"

    hours = "".join(f"{hour:7d}" for hour in range(2, 20, 2))
    lines = []
    for line in (REFERENCE / "heard-map.voa").read_text().splitlines():
        if line.startswith(("Months", "Ssns", "Freqs")):
            line = nine(line)
        elif line.startswith("Hours"):
            line = f"{line.split(':')[0]}:{hours}"
        lines.append(line)
    results = engine.run(EngineJob(RunKind.AREA, "\n".join(lines) + "\n", check_maps, maps=9))
    titles = [text.splitlines()[1] for text in results]
    assert [f"{hour:02d}ut" in title for hour, title in zip(range(2, 20, 2), titles)] == [True] * 9
    # The ninth map is 18 UTC, the same as the stored single map.
    assert_same_map((REFERENCE / "heard-map.out").read_text(), results[8])


def test_long_accented_folder(install, tmp_path):
    """Behaviour 1: the engine fails on a long path; the runner avoids it."""
    # Over the engine's 128, but the files inside stay under Windows' own 260.
    name = "Jürgen with a long profile name"
    base = tmp_path / name.ljust(135 - len(str(tmp_path / "app" / "data")), "x")
    data = base / "app" / "data"
    shutil.copytree(install.data, data, copy_function=shutil.copyfile)
    assert len(str(data)) > 128
    direct = base / "direct"
    direct.mkdir()
    (direct / "voacapx.dat").write_text(CIRCUIT)
    run_directly(install, direct, data, stdin=subprocess.DEVNULL)
    assert not (direct / "voacapx.out").exists()

    moved = EngineInstall(install.executable, data, install.launcher)
    (result,) = EngineRunner(moved, base / "jobs").run(
        EngineJob(RunKind.CIRCUIT, CIRCUIT, check_circuit)
    )
    assert differences((REFERENCE / "circuit.out").read_text(), result) == (0, 0)


def test_error_that_waits_for_a_key(install, tmp_path):
    """Behaviour 2: with the keyboard open, a wrong antenna name hangs the engine."""
    (tmp_path / "voacapx.dat").write_text(MISSING_ANTENNA)
    command = [*install.launcher, str(install.executable), "-s", "--run-dir=."]
    process = subprocess.Popen(
        [*command, relative_data(install, tmp_path)],
        cwd=tmp_path,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        with pytest.raises(subprocess.TimeoutExpired):
            process.wait(timeout=4)
    finally:
        process.stdin.close()  # this is what lets it finish
        process.wait(timeout=20)


def test_failure_with_success_code(install, engine, tmp_path):
    """Behaviour 3: the exit code alone cannot be trusted."""
    folder = tmp_path / "direct"
    folder.mkdir()
    (folder / "voacapx.dat").write_text(MISSING_ANTENNA)
    done = run_directly(
        install, folder, relative_data(install, folder), stdin=subprocess.DEVNULL
    )
    assert done.returncode == 0
    assert not (folder / "voacapx.out").exists()
    with pytest.raises(EngineFailed, match="sample.zz"):
        engine.run(EngineJob(RunKind.CIRCUIT, MISSING_ANTENNA, check_circuit))


def test_failed_run_leaves_the_old_result(install, engine, tmp_path):
    """Behaviour 4: reusing a folder would show the previous result as new."""
    folder = tmp_path / "direct"
    folder.mkdir()
    data = relative_data(install, folder)
    (folder / "voacapx.dat").write_text(CIRCUIT)
    run_directly(install, folder, data, stdin=subprocess.DEVNULL)
    before = (folder / "voacapx.out").read_bytes()
    (folder / "voacapx.dat").write_text(MISSING_ANTENNA)
    run_directly(install, folder, data, stdin=subprocess.DEVNULL)
    assert (folder / "voacapx.out").read_bytes() == before

    engine.run(EngineJob(RunKind.CIRCUIT, CIRCUIT, check_circuit))
    with pytest.raises(EngineFailed):
        engine.run(EngineJob(RunKind.CIRCUIT, MISSING_ANTENNA, check_circuit))


def test_damaged_input_is_reported(engine):
    damaged = CIRCUIT.replace("CIRCUIT   35.80N", "CIRCUIT   garbage")
    with pytest.raises(EngineFailed):
        engine.run(EngineJob(RunKind.CIRCUIT, damaged, check_circuit))


def test_magnetic_pole_file_is_used(install, engine, tmp_path):
    """Upstream misses this file and silently uses an older position."""
    data = tmp_path / "data"
    shutil.copytree(install.data, data, copy_function=shutil.copyfile)
    for path in (data, data / "database"):
        path.chmod(0o755)
    (data / "database" / "north_pole.txt").write_text("70.0 -100.0\n")
    moved = EngineRunner(
        EngineInstall(install.executable, data, install.launcher), tmp_path / "moved"
    )
    job = EngineJob(RunKind.CIRCUIT, CIRCUIT, check_circuit)
    assert engine.run(job) != moved.run(job)


def test_map_run_deletes_nothing_beside_the_data(install, tmp_path):
    """Upstream deletes files named after the data folder, such as data.1."""
    data = tmp_path / "data"
    shutil.copytree(install.data, data, copy_function=shutil.copyfile)
    neighbours = [tmp_path / f"data.{number}" for number in range(1, 10)]
    for path in neighbours:
        path.write_text("keep")
    deck = (REFERENCE / "heard-map.voa").read_text(encoding="ascii")
    EngineRunner(
        EngineInstall(install.executable, data, install.launcher), tmp_path / "jobs"
    ).run(EngineJob(RunKind.AREA, deck, check_maps))
    assert all(path.exists() for path in neighbours)


def test_input_that_ends_early_reports_the_reason(engine):
    cut = CIRCUIT.replace("QUIT\n", "")
    with pytest.raises(EngineFailed, match="EOF read"):
        engine.run(EngineJob(RunKind.CIRCUIT, cut, check_circuit))
