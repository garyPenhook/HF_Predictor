"""Run the VOACAP engine as a separate program and refuse doubtful results.

The engine can exit with a success code after failing, wait for a key press on
an error, and leave an old result in place. Each run therefore has its own new
folder, closed keyboard input, a time limit, and checks on what came back.
"""

import enum
import hashlib
import os
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

MAX_MAPS = 9  # the Windows engine stops at 9 map settings in one run
MAX_DATA_PATH = 120  # the engine cuts paths at 128 characters without a warning
MESSAGES = "engine-messages.txt"
ERRORS = "engine-errors.txt"
POLL_SECONDS = 0.02
KEEP_FAILED_DAYS = 7


class EngineError(Exception):
    """A run gave no usable result. `job_dir` is the kept folder, if any."""

    def __init__(self, message: str, job_dir: Path | None = None):
        super().__init__(message)
        self.job_dir = job_dir


class EngineStartError(EngineError):
    """The engine could not be started."""


class EngineTimeout(EngineError):
    """The engine did not finish in time and was stopped."""


class EngineCancelled(EngineError):
    """The run was stopped because nobody needs it any more."""


class EngineFailed(EngineError):
    """The engine reported an error."""


class IncompleteOutput(EngineError):
    """The engine reported success but its result is missing or cut short."""


class RunKind(enum.Enum):
    CIRCUIT = enum.auto()
    AREA = enum.auto()  # where am I heard?
    AREA_INVERSE = enum.auto()  # what can I hear?


@dataclass(frozen=True)
class EngineInstall:
    executable: Path
    data: Path
    launcher: tuple[str, ...] = ()  # put before the program, such as ("wine",)


@dataclass(frozen=True)
class EngineJob:
    """Input text, and a check that raises IncompleteOutput on a partial result."""

    kind: RunKind
    deck: str
    check: Callable[[tuple[str, ...]], None]
    maps: int = 1
    files: Mapping[str, str] = field(default_factory=dict)  # extra files, by name
    background: bool = False  # give way to everything else on the computer

    def __post_init__(self) -> None:
        limit = 1 if self.kind is RunKind.CIRCUIT else MAX_MAPS
        if not 1 <= self.maps <= limit:
            raise ValueError(f"maps must be from 1 to {limit}, not {self.maps}")


class EngineRunner:
    """Runs jobs. One instance can be used from several threads at once."""

    def __init__(self, install: EngineInstall, jobs_root: Path, timeout: float = 60):
        self._program = [*install.launcher, str(install.executable.absolute())]
        self._timeout = timeout
        try:
            jobs_root.mkdir(parents=True, exist_ok=True)
            self._jobs_root = jobs_root.resolve()
            self._data = _data_argument(install.data.resolve(), self._jobs_root)
            # The version file covers the data only, so the program is added.
            self.fingerprint = (
                (install.data / "engine-version.txt").read_text(encoding="ascii").strip()
                + "-"
                + hashlib.sha256(install.executable.read_bytes()).hexdigest()
            )
        except OSError as error:
            raise EngineStartError(f"Cannot prepare the engine folders: {error}") from error

    def run(self, job: EngineJob, cancel: threading.Event | None = None) -> tuple[str, ...]:
        """Return the text of each result file, in order.

        Setting `cancel` from another thread stops the engine and raises
        EngineCancelled.
        """
        deck = job.deck.encode("ascii")
        files = {name: text.encode("ascii") for name, text in job.files.items()}
        if job.kind is RunKind.CIRCUIT:
            deck_name, arguments, outputs = "voacapx.dat", [], ["voacapx.out"]
        else:
            method = "area" if job.kind is RunKind.AREA else "inv"
            deck_name, arguments = "map.voa", [method, "calc", "map.voa"]
            outputs = [f"map.vg{number}" for number in range(1, job.maps + 1)]

        job_dir = None
        try:
            job_dir = Path(tempfile.mkdtemp(prefix="job-", dir=self._jobs_root))
            for name, content in files.items():
                (job_dir / name).write_bytes(content)
            (job_dir / deck_name).write_bytes(deck)
            command = [*self._program, "-s", "--run-dir=.", self._data, *arguments]
            self._execute(job_dir, command, cancel or threading.Event(), job.background)
            results = tuple(_read_output(job_dir, name) for name in outputs)
        except EngineCancelled:
            shutil.rmtree(job_dir, ignore_errors=True)
            raise
        except OSError as error:
            raise EngineStartError(f"Cannot run the engine: {error}", job_dir) from error
        try:
            job.check(results)
        except Exception as error:
            # A result the check cannot even read is as unusable as a partial one.
            raise IncompleteOutput(f"The engine result is not usable: {error}", job_dir) from error
        shutil.rmtree(job_dir, ignore_errors=True)
        return results

    def _execute(
        self, job_dir: Path, command: list[str], cancel: threading.Event, background: bool
    ) -> None:
        with open(job_dir / MESSAGES, "wb") as messages, open(job_dir / ERRORS, "wb") as errors:
            if cancel.is_set():
                raise EngineCancelled("The run was cancelled")
            # Without this a console window flashes up on Windows.
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            if background:
                flags |= getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
            process = subprocess.Popen(
                command,
                cwd=job_dir,
                stdin=subprocess.DEVNULL,
                stdout=messages,
                stderr=errors,
                creationflags=flags,
            )
            if background and hasattr(os, "setpriority"):
                try:
                    os.setpriority(os.PRIO_PROCESS, process.pid, 10)
                except OSError:
                    pass  # finished already
            deadline = time.monotonic() + self._timeout
            try:
                while True:
                    try:
                        code = process.wait(POLL_SECONDS)
                        break
                    except subprocess.TimeoutExpired:
                        pass
                    if cancel.is_set():
                        raise EngineCancelled("The run was cancelled")
                    if time.monotonic() > deadline:
                        raise EngineTimeout(
                            f"The engine did not finish within {self._timeout:g} seconds", job_dir
                        )
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        messages_text = _read_text(job_dir / MESSAGES).strip()
        errors_text = _read_text(job_dir / ERRORS).strip()
        # In silent mode a good run prints nothing. Fortran may still add
        # harmless notes about rounding ("Note: ...") to the error stream.
        complaints = [
            line for line in errors_text.splitlines() if line and not line.startswith("Note:")
        ]
        if code or messages_text or complaints:
            detail = "\n".join(filter(None, (messages_text, errors_text))) or "no message"
            raise EngineFailed(f"The engine failed (code {code}): {detail}", job_dir)


def clean_old_jobs(jobs_root: Path) -> None:
    """Delete folders of runs that failed, or were cut off, over a week ago."""
    limit = time.time() - KEEP_FAILED_DAYS * 86400
    for path in jobs_root.glob("job-*"):
        try:
            if path.stat().st_mtime < limit:
                shutil.rmtree(path, ignore_errors=True)
        except OSError:
            pass  # gone already


def _read_text(path: Path) -> str:
    return path.read_text(encoding="ascii", errors="replace")


def _read_output(job_dir: Path, name: str) -> str:
    path = job_dir / name
    text = _read_text(path) if path.is_file() else ""
    if not text.strip():
        raise IncompleteOutput(f"The engine reported success but wrote no {name}", job_dir)
    return text


def _data_argument(data: Path, jobs_root: Path) -> str:
    """Path of the data folder as seen from inside a job folder.

    Relative, because the engine cannot use long absolute paths. If no suitable
    relative path exists, the data is copied beside the job folders.
    """
    version = (data / "engine-version.txt").read_text(encoding="ascii").strip()
    try:
        relative = Path(os.path.relpath(data, jobs_root / "job")).as_posix()
        if relative.isascii() and len(relative) <= MAX_DATA_PATH:
            return relative
    except ValueError:
        pass  # different Windows drives
    copy = jobs_root / f"engine-data-{version}"
    _complete_copy(data, copy)
    return f"../{copy.name}"


def _complete_copy(data: Path, copy: Path) -> None:
    """Copy every file that is missing or has the wrong size.

    Each file appears whole or not at all, so several program copies can do
    this at once, and a copy damaged by a cache cleaner is repaired.
    """
    for source in data.rglob("*"):
        if not source.is_file():
            continue
        target = copy / source.relative_to(data)
        if _same_size(source, target):
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        handle, name = tempfile.mkstemp(prefix="copying-", dir=copy)
        os.close(handle)
        try:
            shutil.copyfile(source, name)
            os.replace(name, target)
        except OSError:
            Path(name).unlink(missing_ok=True)
            if not _same_size(source, target):  # otherwise someone else was first
                raise


def _same_size(source: Path, target: Path) -> bool:
    return target.is_file() and target.stat().st_size == source.stat().st_size
