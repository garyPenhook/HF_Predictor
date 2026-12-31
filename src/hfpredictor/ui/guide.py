"""The user guide, which ships with the program."""

import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import QTextBrowser, QVBoxLayout, QWidget

FILE = Path(__file__).parents[1] / "data" / "guide.md"


class GuideWindow(QWidget):
    """A window of its own. With a parent it would always cover the main one."""

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("HF Predictor guide")
        self.text = QTextBrowser()
        self.text.setOpenLinks(False)
        self.text.anchorClicked.connect(open_link)
        self.text.setMarkdown(FILE.read_text(encoding="utf-8"))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.text)
        self.resize(640, 640)


def open_link(link: QUrl) -> None:
    if sys.platform == "linux" and hasattr(sys, "_MEIPASS"):
        try:
            subprocess.Popen(
                ["xdg-open", link.toString()],
                env=system_environment(os.environ),
                start_new_session=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return
        except OSError:
            pass  # no xdg-open: let Qt try
    QDesktopServices.openUrl(link)


def system_environment(current: dict) -> dict:
    """Without the package's own libraries, which would confuse a browser."""
    found = dict(current)
    before = found.pop("LD_LIBRARY_PATH_ORIG", None)
    found.pop("LD_LIBRARY_PATH", None)
    if before:
        found["LD_LIBRARY_PATH"] = before
    return found
