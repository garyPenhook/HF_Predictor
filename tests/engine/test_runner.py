import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from hfpredictor.engine import runner as runner_module
from hfpredictor.engine.runner import (
    EngineError,
    EngineFailed,
    EngineInstall,
    EngineJob,
    EngineRunner,
    EngineStartError,
    EngineTimeout,
    IncompleteOutput,
    RunKind,
)

FAKE = Path(__file__).with_name("fake_engine.py")


def ends_properly(outputs):
    if not outputs[0].endswith("END\n"):
        raise IncompleteOutput("no end marker")


def accept(outputs):
    pass


def circuit(deck, check=ends_properly):
    return EngineJob(RunKind.CIRCUIT, deck + "\n", check)


@pytest.fixture
def install(tmp_path):
    data = tmp_path / "app" / "data"
    data.mkdir(parents=True)
    (data / "marker.txt").write_text("the data")
    (data / "engine-version.txt").write_text("1.2-abc\n")
    return EngineInstall(FAKE, data, launcher=(sys.executable,))


@pytest.fixture
def jobs(tmp_path):
    return tmp_path / "cache" / "jobs"


def test_good_run_returns_text_and_removes_folder(install, jobs):
    assert EngineRunner(install, jobs).run(circuit("ok hello")) == ("hello\nEND\n",)
    assert list(jobs.iterdir()) == []


def test_timeout_stops_the_engine_and_keeps_the_folder(install, jobs):
    start = time.monotonic()
    with pytest.raises(EngineTimeout) as error:
        EngineRunner(install, jobs, timeout=0.5).run(circuit("sleep 30"))
    assert time.monotonic() - start < 10
    assert (error.value.job_dir / "voacapx.dat").read_text() == "sleep 30\n"


def test_nonzero_exit_is_refused_and_messages_are_kept(install, jobs):
    with pytest.raises(EngineFailed, match="went wrong") as error:
        EngineRunner(install, jobs).run(circuit("exit 3"))
    kept = error.value.job_dir / "engine-errors.txt"
    assert "went wrong" in kept.read_text()


@pytest.mark.parametrize("behaviour", ["silent", "empty"])
def test_success_code_without_a_result_is_refused(install, jobs, behaviour):
    with pytest.raises(IncompleteOutput):
        EngineRunner(install, jobs).run(circuit(behaviour, accept))


@pytest.mark.parametrize("behaviour", ["stdout", "pause", "stop"])
def test_error_text_with_success_code_is_refused(install, jobs, behaviour):
    with pytest.raises(EngineFailed):
        EngineRunner(install, jobs).run(circuit(behaviour))


def test_harmless_fortran_note_is_accepted(install, jobs):
    assert EngineRunner(install, jobs).run(circuit("note x"))


def test_result_refused_by_the_check_keeps_the_folder(install, jobs):
    def refuse(outputs):
        raise IncompleteOutput("only 3 of 24 hours")

    with pytest.raises(IncompleteOutput, match="3 of 24") as error:
        EngineRunner(install, jobs).run(circuit("ok x", refuse))
    assert (error.value.job_dir / "voacapx.out").exists()


def test_any_failure_inside_the_check_keeps_the_folder(install, jobs):
    def broken(outputs):
        float("not a number")

    with pytest.raises(IncompleteOutput, match="not a number") as error:
        EngineRunner(install, jobs).run(circuit("ok x", broken))
    assert error.value.job_dir.is_dir()


def test_keyboard_input_is_closed(install, jobs):
    (text,) = EngineRunner(install, jobs, timeout=10).run(circuit("wait-for-key"))
    assert text.startswith("stdin=''")


def test_missing_program_is_an_engine_error(install, jobs, tmp_path):
    absent = EngineInstall(tmp_path / "absent", install.data)
    with pytest.raises(EngineStartError):
        EngineRunner(absent, jobs).run(circuit("ok x"))


def test_missing_data_is_an_engine_error(tmp_path, jobs):
    with pytest.raises(EngineStartError):
        EngineRunner(EngineInstall(FAKE, tmp_path / "absent"), jobs)


def test_unusable_jobs_folder_is_an_engine_error(install, tmp_path):
    (tmp_path / "file").write_text("")
    with pytest.raises(EngineError):
        EngineRunner(install, tmp_path / "file" / "jobs")


def test_runs_at_the_same_time_do_not_mix(install, jobs):
    engine = EngineRunner(install, jobs)
    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(lambda n: engine.run(circuit(f"ok {n}")), range(24)))
    assert results == [(f"{n}\nEND\n",) for n in range(24)]
    assert list(jobs.iterdir()) == []


@pytest.mark.parametrize("kind, word", [(RunKind.AREA, "area"), (RunKind.AREA_INVERSE, "inv")])
def test_maps_come_back_in_order(install, jobs, kind, word):
    job = EngineJob(kind, "maps 9\n", accept, maps=9)
    expected = tuple(f"{word} {number}\n" for number in range(1, 10))
    assert EngineRunner(install, jobs).run(job) == expected


def test_missing_map_is_refused(install, jobs):
    with pytest.raises(IncompleteOutput, match="map.vg3"):
        EngineRunner(install, jobs).run(EngineJob(RunKind.AREA, "maps 2\n", accept, maps=3))


@pytest.mark.parametrize("kind, maps", [(RunKind.AREA, 0), (RunKind.AREA, 10), (RunKind.CIRCUIT, 2)])
def test_map_count_limits(kind, maps):
    with pytest.raises(ValueError):
        EngineJob(kind, "", accept, maps=maps)


def test_accented_input_is_rejected_before_running(install, jobs):
    with pytest.raises(ValueError):
        EngineRunner(install, jobs).run(circuit("ok Zürich"))
    assert list(jobs.iterdir()) == []


def data_path_used(engine):
    (text,) = engine.run(circuit("data"))
    path, _, marker = text.splitlines()[0].partition("|")
    assert marker == "the data"
    return path


def test_data_is_used_in_place_by_relative_path(install, jobs):
    assert data_path_used(EngineRunner(install, jobs)) == "../../../app/data"


def test_data_is_copied_when_drives_differ(install, jobs, monkeypatch):
    def different_drives(*args):
        raise ValueError("path is on mount 'C:', start on mount 'D:'")

    monkeypatch.setattr(runner_module.os.path, "relpath", different_drives)
    # Two program copies starting together must both end up with the full data.
    with ThreadPoolExecutor(4) as pool:
        engines = list(pool.map(lambda _: EngineRunner(install, jobs), range(4)))
    assert {data_path_used(engine) for engine in engines} == {"../engine-data-1.2-abc"}
    assert [path.name for path in jobs.iterdir()] == ["engine-data-1.2-abc"]


@pytest.mark.parametrize("folder", ["Jürgen", "x" * 130])
def test_data_is_copied_when_its_path_does_not_suit_the_engine(install, jobs, tmp_path, folder):
    moved = tmp_path / folder / "data"
    moved.parent.mkdir()
    install.data.rename(moved)
    engine = EngineRunner(EngineInstall(FAKE, moved, install.launcher), jobs)
    assert data_path_used(engine) == "../engine-data-1.2-abc"


def test_damaged_data_copy_is_repaired(install, jobs, tmp_path):
    moved = tmp_path / "Jürgen" / "data"
    moved.parent.mkdir()
    install.data.rename(moved)
    moved_install = EngineInstall(FAKE, moved, install.launcher)
    EngineRunner(moved_install, jobs)
    copy = jobs / "engine-data-1.2-abc"
    (copy / "marker.txt").unlink()
    (copy / "engine-version.txt").write_text("")
    assert data_path_used(EngineRunner(moved_install, jobs)) == "../engine-data-1.2-abc"
    assert (copy / "engine-version.txt").read_text() == "1.2-abc\n"
