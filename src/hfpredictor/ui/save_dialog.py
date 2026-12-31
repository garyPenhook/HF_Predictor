"""Ask where to save a file."""

from pathlib import Path

from PySide6.QtWidgets import QFileDialog, QWidget


def ask_save_name(parent: QWidget, title: str, name: str, kinds: str) -> str:
    """The chosen path, or "" if none. `name` is suggested, and gives the ending."""
    dialog = QFileDialog(parent, title, str(Path.home() / name), kinds)
    dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
    # The dialog adds the ending itself, so it asks before replacing the real file.
    dialog.setDefaultSuffix(Path(name).suffix.removeprefix("."))
    chosen = dialog.selectedFiles() if dialog.exec() else []
    dialog.deleteLater()
    return chosen[0] if chosen else ""
