"""A button that stays chosen, clearly so on every system."""

from PySide6.QtWidgets import QPushButton

# Windows' own style ignores a button's colours but not its text colour,
# so the whole button is drawn from here.
_STYLE = """
QPushButton {
    background: palette(button); color: palette(button-text);
    border: 1px solid palette(mid); border-radius: 3px; padding: 5px 12px;
}
QPushButton:focus { border-color: palette(highlight); }
QPushButton:checked {
    background: palette(highlight); color: palette(highlighted-text);
    border-color: palette(highlight);
}
QPushButton:checked:focus { border-color: palette(button-text); }
"""


class ChoiceButton(QPushButton):
    def __init__(self, text: str):
        super().__init__(text)
        self.setCheckable(True)
        self.setStyleSheet(_STYLE)
