# HF Predictor

Shows when and where shortwave radio paths open, for hams and shortwave listeners, on Windows and Linux. Predictions come from VOACAP.

**Status:** stage 0 of the [design](docs/DESIGN.md) only. The engine builds and runs from Python. There is no window yet.

## Licence

GPL-3, see [LICENSE](LICENSE). The VOACAP engine in `engine/` has its own terms, see [engine/SOURCE.md](engine/SOURCE.md).

## Build and test

Needs Python 3.11 or later, pytest and gfortran. The Windows engine can be built on Linux with `gfortran-mingw-w64-x86-64`, and tested with Wine.

```
python3 engine/build.py
python3 engine/build.py --target windows
python3 -m pytest
```

Tests for an engine that has not been built are skipped, and pytest says so with `-rs`. The first Windows test on Linux creates a private Wine folder in `build/wine` (about 1.7 GB). It can be deleted at any time.
