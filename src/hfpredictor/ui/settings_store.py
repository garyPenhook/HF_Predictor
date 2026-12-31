"""Keep the user's inputs between sessions."""

import json
import os
import tempfile
import time
from pathlib import Path


class SettingsStore:
    def __init__(self, file: Path):
        self.file = file
        self.unreadable: OSError | None = None

    def load(self) -> dict:
        """The saved values, or nothing. A damaged file is set aside, not lost."""
        try:
            content = json.loads(self._read())
            if isinstance(content, dict):
                return content
        except FileNotFoundError:
            return {}
        except OSError as error:
            # Probably good, but locked. Saving now would destroy it.
            self.unreadable = error
            return {}
        except ValueError:
            pass
        try:
            os.replace(self.file, self.file.with_suffix(".damaged"))
        except OSError:
            pass
        return {}

    def _read(self) -> str:
        """On Windows a virus scanner or backup can hold a file for a moment."""
        for _ in range(4):
            try:
                return self.file.read_text(encoding="utf-8")
            except PermissionError:
                time.sleep(0.1)
        return self.file.read_text(encoding="utf-8")

    def save(self, content: dict) -> None:
        """Replace the file in one step, so a crash cannot leave half of it."""
        if self.unreadable is not None:
            raise OSError(f"the old ones could not be read ({self.unreadable})")
        self.file.parent.mkdir(parents=True, exist_ok=True)
        handle, name = tempfile.mkstemp(dir=self.file.parent, prefix="settings-")
        try:
            with open(handle, "w", encoding="utf-8") as file:
                json.dump(content, file, indent=1, ensure_ascii=False)
            os.replace(name, self.file)
        except OSError:
            Path(name).unlink(missing_ok=True)
            raise
