"""Where the engine is, in a package or in the source folder."""

import os
import sys
from pathlib import Path

from hfpredictor.engine.runner import EngineInstall


def find_engine() -> EngineInstall:
    if "HFPREDICTOR_ENGINE" in os.environ:
        folder = Path(os.environ["HFPREDICTOR_ENGINE"])
    elif hasattr(sys, "_MEIPASS"):  # set by the packaging tool
        folder = Path(sys._MEIPASS) / "engine"
    else:
        target = "windows" if os.name == "nt" else "linux"
        folder = Path(__file__).resolve().parents[2] / "build" / "engine" / target
    program = folder / ("voacapl.exe" if os.name == "nt" else "voacapl")
    if not program.is_file():
        raise FileNotFoundError(f"The VOACAP engine is missing: {program}")
    return EngineInstall(program, folder / "data")
