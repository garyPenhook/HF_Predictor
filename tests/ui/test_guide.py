"""The guide must open, and must name controls as the window does."""

import re
import sys
from pathlib import Path

from PySide6.QtCore import QUrl
from PySide6.QtWidgets import QAbstractButton, QLabel

from hfpredictor.__main__ import ICON, RUNNING
from hfpredictor.ui import guide as module
from hfpredictor.ui.guide import FILE, system_environment
from ui.test_window import engine, open_window, window  # noqa: F401  (fixtures)


def test_guide_opens_once(window):  # noqa: F811
    window.guide_button.click()
    first = window._guide
    assert first.isVisible() and "Group chart" in first.text.toPlainText()
    window.guide_button.click()
    assert window._guide is first


def test_guide_uses_the_names_on_the_screen(window):  # noqa: F811
    shown = {button.text() for button in window.findChildren(QAbstractButton)}
    shown |= {label.text() for label in window.findChildren(QLabel)}
    guide = FILE.read_text(encoding="utf-8")
    for name in ("Ham", "SWL", "Add path", "Get from NOAA", "Update from NOAA", "Good means",
                 "Multiply by"):  # fmt: skip
        assert name in guide and name in shown, name
    assert re.search("up to 18 paths", guide)


def test_guide_does_not_cover_the_window_and_closes_with_it(window):  # noqa: F811
    window.guide_button.click()
    assert window._guide.windowHandle().transientParent() is None
    window.close()
    assert not window._guide.isVisible()


def test_a_browser_does_not_get_the_packages_libraries(monkeypatch):
    assert system_environment({"A": "1", "LD_LIBRARY_PATH": "/x"}) == {"A": "1"}
    both = {"LD_LIBRARY_PATH": "/x", "LD_LIBRARY_PATH_ORIG": "/own"}
    assert system_environment(both) == {"LD_LIBRARY_PATH": "/own"}

    started = []
    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "_MEIPASS", "/x", raising=False)
    monkeypatch.setenv("LD_LIBRARY_PATH", "/x")
    monkeypatch.setattr(
        module.subprocess, "Popen", lambda command, **options: started.append((command, options))
    )
    module.open_link(QUrl("https://example.org/"))
    ((command, options),) = started
    assert command == ["xdg-open", "https://example.org/"]
    assert "LD_LIBRARY_PATH" not in options["env"]


def test_icon_and_the_installers_sign():
    assert ICON.is_file()
    script = Path(__file__).parents[2] / "packaging" / "windows.iss"
    assert f"AppMutex={RUNNING}\n" in script.read_text(encoding="utf-8")
