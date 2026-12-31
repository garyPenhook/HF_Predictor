# Stage 0: Engine Implementation Plan

**Goal:** Build the pinned VOACAP engine for Linux and Windows, prove both builds give the expected numbers, and run it safely from Python.

**Architecture:** `engine/` holds a copy of voacapl 0.7.7 with small listed fixes and a Python build script. `src/hfpredictor/engine/` holds a runner that starts the engine as a separate program in a fresh job folder and refuses any result it cannot trust. File-format writers and readers belong to stages 1 and 2; the runner takes the input text and a check function.

**Tech stack:** Python 3.11+, standard library only at this stage, pytest, gfortran, MinGW-w64 gfortran, Wine for local Windows checks.

**Spec:** `docs/DESIGN.md`, sections 2, 6.2, 7 (stage 0) and 8.

**Execution:** in one session, without separate agents.

## Global constraints

- voacapl 0.7.7, commit c12a98b348c39f36f2659b8b3aa97b86284c8a1d. Changes to source files are small and listed in `engine/SOURCE.md`.
- The GPL-3 programs `dst2csv.f90` and `dst2ascii.f90` are not copied.
- The engine data folder is read-only for every run.
- At most 9 map settings per run.
- No drawing or window code below `ui/`.

## Review focus

1. Data folder reached by a long or accented path: the run must still work.
2. Program and cache on different Windows drives: the data is copied beside the jobs once, even when two runs start together.
3. Output cut short with exit code 0: refused.
4. Engine program missing or not executable: a clear engine error, not a bare OSError.
5. Two runs at the same moment: separate folders, both correct.

## Tasks

### Task 1: Source and build script
Files: `engine/voacapl/`, `engine/data/`, `engine/coeffs/`, `engine/SOURCE.md`, `engine/build.py`, `pyproject.toml`

- [x] Copy only the source files the upstream makefiles list, plus the data the engine and later stages read.
- [x] `build.py [--target linux|windows] [--fc CMD] [--out DIR]` compiles in parallel, links with static Fortran libraries, generates the binary coefficient files and writes `data/engine-version.txt` (version and a hash of the data).
- [x] Both targets build with no failed file.

### Task 2: Runner
Files: `src/hfpredictor/engine/runner.py`; test `tests/engine/test_runner.py`

Interfaces:
- `EngineInstall(executable: Path, data: Path, launcher: tuple[str, ...] = ())`
- `RunKind.CIRCUIT | AREA | AREA_INVERSE`
- `EngineJob(kind: RunKind, deck: str, check: Callable[[str], None])`; `check` raises `IncompleteOutput`
- `EngineRunner(install, jobs_root: Path, timeout: float = 60).run(job) -> str`
- `EngineError(message, job_dir)` with subclasses `EngineStartError`, `EngineTimeout`, `EngineFailed`, `IncompleteOutput`

- [x] Tests with a stand-in engine: time-out, non-zero exit, exit 0 with no output, error text with exit 0, cut-off output, failed folder kept, good folder deleted, missing program, input closed, separate folders, data copy when no relative path is possible.
- [x] Implement, tests pass.

### Task 3: Comparison with stored output
Files: `tests/engine/compare.py`, `tests/engine/test_engine.py`, `tests/engine/reference/`

- [x] Cases: the upstream circuit, a "where am I heard" map and a "what can I hear" map, on Linux and on Windows under Wine.
- [x] Tolerance: circuit against upstream's output, at most 0.1 per value and 2 rows of 628; circuit against our stored output, identical; maps, at most one unit in the last printed digit, or two at the poles.
- [x] The engine behaviours in section 2 each have a test with the real engine.
- [x] Windows tests skip with a stated reason when Wine or the Windows build is absent.
