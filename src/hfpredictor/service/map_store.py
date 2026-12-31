"""Finished maps on disk, so that they need not be calculated again."""

import itertools
import os
import tempfile
import zlib
from pathlib import Path


TIDY_EVERY = 100  # maps added


class MapStore:
    """Text by key. Losing or damaging a file only costs a new calculation."""

    def __init__(self, folder: Path, limit_bytes: int = 200_000_000):
        self._folder = folder
        self._limit = limit_bytes
        self._added = itertools.count(1)  # safe to use from several threads

    def get(self, key: str) -> str | None:
        path = self._folder / f"{key}.map"
        try:
            text = zlib.decompress(path.read_bytes()).decode("ascii")
            os.utime(path)  # recently used ones are kept longest
            return text
        except (OSError, ValueError, zlib.error):
            return None

    def put(self, key: str, text: str) -> None:
        try:
            self._folder.mkdir(parents=True, exist_ok=True)
            handle, name = tempfile.mkstemp(dir=self._folder, prefix="writing-")
            try:
                with open(handle, "wb") as file:
                    file.write(zlib.compress(text.encode("ascii"), 1))
                os.replace(name, self._folder / f"{key}.map")
            except OSError:
                Path(name).unlink(missing_ok=True)
        except OSError:
            pass  # a full disk must not spoil the prediction
        if next(self._added) % TIDY_EVERY == 0:
            self.tidy()

    def tidy(self) -> None:
        """Remove the least recently used maps above the limit."""
        found = []
        try:
            paths = list(self._folder.iterdir())
        except OSError:
            return
        for path in paths:
            try:
                state = path.stat()
            except OSError:
                continue  # just renamed or removed
            found.append((state.st_mtime, state.st_size, path))
        total = sum(size for _, size, _ in found)
        for _, size, path in sorted(found, key=lambda item: item[0]):
            if total <= self._limit:
                break
            try:
                path.unlink()
                total -= size
            except OSError:
                pass
