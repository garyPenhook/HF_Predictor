"""Predict one world map."""

import hashlib
import re
import threading

from hfpredictor.engine.deck import antenna_files, map_deck
from hfpredictor.engine.runner import EngineJob, EngineRunner, RunKind
from hfpredictor.model.coverage import GRID, CoverageMap, Direction, MapPoint, MapRequest

_HEADING_LINES = 3
# Columns of the six numbers used, 6 characters each after the position.
_MUF, _MODE, _ANGLE, _SIGNAL, _SNR, _RELIABILITY = (26 + 6 * n for n in (0, 1, 2, 8, 10, 12))


def map_key(runner: EngineRunner, request: MapRequest) -> str:
    """Different whenever anything that affects the answer is different.

    It covers the engine itself and exactly what the engine is given.
    """
    parts = [runner.fingerprint, request.direction.name, map_deck(request)]
    for name, text in sorted(antenna_files(request).items()):
        parts += [name, text]
    return hashlib.sha256("\0".join(parts).encode("ascii")).hexdigest()


def run_map(
    runner: EngineRunner, request: MapRequest, cancel: threading.Event | None = None
) -> str:
    """The engine's output, checked to be complete."""
    heard = request.direction is Direction.HEARD
    job = EngineJob(
        RunKind.AREA if heard else RunKind.AREA_INVERSE,
        map_deck(request),
        lambda outputs: read_map(outputs[0], request) and None,
        files=antenna_files(request),
        background=True,
    )
    return runner.run(job, cancel)[0]


def read_map(text: str, request: MapRequest) -> CoverageMap:
    """Read the output. Raises ValueError if anything expected is missing."""
    lines = text.splitlines()
    if len(lines) != GRID * GRID + _HEADING_LINES:
        raise ValueError(f"{len(lines) - _HEADING_LINES} of {GRID * GRID} map points found")
    # The title ends like "57deg 18ut 11.850MHz Jun 100ssn/Long".
    wanted = rf" {request.hour or 24:02d}ut .* {request.sunspots}ssn(/Long)?"
    title = re.search(wanted, lines[1])
    if title is None or bool(title[1]) != request.long_path:
        raise ValueError("the map is for another hour, sunspot number or path")
    points = []
    for number, line in enumerate(lines[_HEADING_LINES:]):
        row, column = divmod(number, GRID)
        if (int(line[0:3]), int(line[3:6])) != (column + 1, row + 1):
            raise ValueError(f"map point {number + 1} is out of place")
        points.append(
            MapPoint(
                muf=float(line[_MUF : _MUF + 6]),
                mode=line[_MODE : _MODE + 6].strip(),
                angle=float(line[_ANGLE : _ANGLE + 6]),
                signal=float(line[_SIGNAL : _SIGNAL + 6]),
                snr=float(line[_SNR : _SNR + 6]),
                reliability=float(line[_RELIABILITY : _RELIABILITY + 6]),
            )
        )
    return CoverageMap(request, tuple(points))
