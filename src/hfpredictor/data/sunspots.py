"""Predicted smoothed sunspot numbers, by month."""

import json
import math
import os
import re
import ssl
import tempfile
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from pathlib import Path

UPDATE_URL = "https://services.swpc.noaa.gov/json/solar-cycle/predicted-solar-cycle.json"
SUPPLIED = Path(__file__).with_name("sunspots.json")
# VOACAP's ionosphere data uses the numbering from before 2015. The choices
# are explained in docs/DESIGN.md, section 5.2.
SCALES = {"0.7 (usual)": 0.7, "0.6 (ITU)": 0.6, "None": 1.0}
_BUNDLES = (
    "/etc/ssl/certs/ca-certificates.crt",  # Debian, Ubuntu, Arch
    "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem",  # Fedora
    "/etc/pki/tls/certs/ca-bundle.crt",  # older Fedora
    "/etc/ssl/ca-bundle.pem",  # openSUSE
    "/etc/ssl/cert.pem",
)
_MAX_BYTES = 5_000_000
_MONTH = re.compile(r"\d{4}-(0[1-9]|1[0-2])")


@dataclass(frozen=True)
class SunspotTable:
    source: str
    retrieved: str
    values: dict[str, float]

    def number(self, year: int, month: int) -> float | None:
        return self.values.get(f"{year:04d}-{month:02d}")


def load_sunspots(updated: Path) -> SunspotTable:
    """The newer of the updated file and the supplied one. Damage is ignored."""
    supplied = _read(SUPPLIED)
    try:
        table = _read(updated)
    except (OSError, ValueError):
        return supplied
    return table if table.retrieved >= supplied.retrieved else supplied


def update_sunspots(updated: Path, fetch: Callable[[], bytes] | None = None) -> SunspotTable:
    """Download the public file and save it. Raises OSError or ValueError."""
    entries = json.loads((fetch or _download)())
    if not isinstance(entries, list):
        raise ValueError("The sunspot file has an unexpected layout")
    try:
        values = {entry["time-tag"]: entry["predicted_ssn"] for entry in entries}
    except (KeyError, TypeError):
        raise ValueError("The sunspot file has an unexpected layout") from None
    content = {
        "source": "NOAA Space Weather Prediction Center",
        "retrieved": date.today().isoformat(),
        "values": values,
    }
    table = _check(content)
    updated.parent.mkdir(parents=True, exist_ok=True)
    handle, name = tempfile.mkstemp(dir=updated.parent, prefix="sunspots-")
    try:
        with open(handle, "w", encoding="utf-8") as file:
            json.dump(content, file, indent=1)
        os.replace(name, updated)
    except OSError:
        Path(name).unlink(missing_ok=True)
        raise
    return table


def _certificates() -> ssl.SSLContext:
    """A packaged program looks where the build system kept its certificates.

    Other Linux systems keep them elsewhere, so add the first bundle found.
    """
    context = ssl.create_default_context()
    for bundle in _BUNDLES:
        if os.path.isfile(bundle):
            context.load_verify_locations(bundle)
            break
    return context


def _download() -> bytes:
    with urllib.request.urlopen(UPDATE_URL, timeout=15, context=_certificates()) as reply:
        content = reply.read(_MAX_BYTES + 1)
    if len(content) > _MAX_BYTES:
        raise ValueError("The sunspot file is far larger than expected")
    return content


def _read(path: Path) -> SunspotTable:
    return _check(json.loads(path.read_text(encoding="utf-8")))


def _check(content: object) -> SunspotTable:
    try:
        source, retrieved, values = (content[k] for k in ("source", "retrieved", "values"))
        good = len(values) >= 6 and all(
            _MONTH.fullmatch(month)
            and isinstance(number, (int, float))
            and math.isfinite(number)
            and 0 <= number <= 400
            for month, number in values.items()
        )
        date.fromisoformat(retrieved)
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError("The sunspot file has an unexpected layout") from error
    if not good:
        raise ValueError("The sunspot file has unusable values")
    return SunspotTable(str(source), retrieved, {k: float(v) for k, v in values.items()})
