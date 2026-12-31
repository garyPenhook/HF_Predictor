# HF Predictor

[![Tests](https://github.com/garyPenhook/HF_Predictor/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/garyPenhook/HF_Predictor/actions/workflows/tests.yml)
[![Release](https://img.shields.io/github/v/release/garyPenhook/HF_Predictor?include_prereleases)](https://github.com/garyPenhook/HF_Predictor/releases)
[![Downloads](https://img.shields.io/github/downloads/garyPenhook/HF_Predictor/total)](https://github.com/garyPenhook/HF_Predictor/releases)
[![Licence](https://img.shields.io/github/license/garyPenhook/HF_Predictor?label=licence)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue)](pyproject.toml)
![Linux and Windows](https://img.shields.io/badge/platform-Linux%20%7C%20Windows-blue)
[![Last commit](https://img.shields.io/github/last-commit/garyPenhook/HF_Predictor)](https://github.com/garyPenhook/HF_Predictor/commits/main)
[![Open issues](https://img.shields.io/github/issues/garyPenhook/HF_Predictor)](https://github.com/garyPenhook/HF_Predictor/issues)

Shows when and where shortwave radio paths open, for hams and shortwave listeners, on Windows and Linux. Predictions come from VOACAP.

**Status:** stage 3 of the [design](docs/DESIGN.md). The Circuit tab shows which bands open at which hour between two places. The Coverage map shows where in the world you are heard, or what you can hear, hour by hour or band by band. The Group chart shows up to 18 paths at one hour.

Each end of the path can be a place (country, call sign prefix, city or broadcast site), a grid square of 2, 4 or 6 characters, or coordinates. Any location can be saved under a name.

A line at the top can show today's space weather from NOAA: solar flux, A and K indices, radio blackouts and storms. It is kept apart from the predictions, which are for a typical day of the month. The same button gets NOAA's live map of the ionosphere (2.5 MB), and the lower Circuit chart then shows the highest usable frequency on your path now, beside VOACAP's value for the month.

"Get heard reports" fetches the last three days from the [Reverse Beacon Network](https://www.reversebeacon.net/), about 5 MB a day, and marks the bands and hours at which Morse signals really were heard between the areas around both ends.

![The Circuit tab, showing which bands open at which hour from Connecticut to Munich](docs/images/circuit.png)

![The Coverage map, showing where a station in London is heard on 20 m](docs/images/coverage.png)

![The Group chart, showing 18 paths from Connecticut by band](docs/images/group.png)

Click the map to choose the other end of the path. A map can be saved as a picture, or a whole day as an animation.

Each path in a group keeps its own antennas, power, mode and bands. The chart follows the clock, or looks up to 23 hours ahead. Groups can be saved, renamed and copied. All times in the program are UTC.

## Download

From the [releases page](https://github.com/garyPenhook/HF_Predictor/releases):

- **Windows 10 or 11:** the `setup.exe`. It needs no administrator. It is not signed, so Windows may warn about it: choose "More info", then "Run anyway".
- **Debian, Ubuntu and relatives:** the `.deb`, installed with `sudo apt install ./hf-predictor_*.deb`.
- **Other Linux systems:** the `.AppImage`. Allow it to run as a program, then start it.
- The `.zip` and `.tar.gz` files run from any folder without installing.

Linux systems must be at least as new as Ubuntu 24.04 (glibc 2.39). How to use the program is in the [guide](src/hfpredictor/data/guide.md), which is also behind its "Guide" button.

## Licence

GPL-3, see [LICENSE](LICENSE). The VOACAP engine in `engine/` has its own terms, see [engine/SOURCE.md](engine/SOURCE.md).

## Build and test

Needs Python 3.11 or later, PySide6 6.8 or later, Pillow, pytest and gfortran. The Windows engine can be built on Linux with `gfortran-mingw-w64-x86-64`, and tested with Wine.

```
python3 engine/build.py
python3 engine/build.py --target windows
python3 -m pytest
PYTHONPATH=src python3 -m hfpredictor
```

`packaging/build_package.py --test --archive` makes a package that needs no Python or Fortran, using PyInstaller, and checks that it starts. A Linux package needs a system at least as new as the one it was built on. `packaging/build_installers.py` then makes the installers: the `.deb` and AppImage on Linux, or the setup program on Windows, where it needs Inno Setup 6.

Tests for an engine that has not been built are skipped, and pytest says so with `-rs`. The first Windows test on Linux creates a private Wine folder in `build/wine` (about 1.7 GB). It can be deleted at any time.
