"""One end of the path, entered as a place, a grid square or coordinates."""

import enum
from collections.abc import Callable

from PySide6.QtCore import QSignalBlocker, QStringListModel, Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QCompleter,
    QGridLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QToolButton,
    QWidget,
)

from hfpredictor.data.places import Place, PlaceList, plain
from hfpredictor.model.location import (
    Location,
    format_coordinates,
    format_grid,
    parse_coordinates,
    parse_grid,
)


class Entry(enum.Enum):
    PLACE = "Place"
    GRID = "Grid square"
    COORDINATES = "Coordinates"


_HINTS = {
    Entry.PLACE: "Country, call sign prefix or city",
    Entry.GRID: "IO91 or IO91wm",
    Entry.COORDINATES: "51.5, -0.12 or 51 30 N 0 7 W",
}


_CHOOSE = "Choose from the list, or press Enter for the first"


class SavedPlaces:
    """The supplied places with the user's own ones first."""

    def __init__(self, supplied: list[Place], own: list[Location] = ()):
        self._supplied = supplied
        self.own = list(own)
        self._listeners: list[Callable[[], None]] = []
        self._rebuild()

    def _rebuild(self) -> None:
        self.places = PlaceList(
            [Place(place.name, "saved", place) for place in self.own] + self._supplied
        )

    def on_change(self, listener: Callable[[], None]) -> None:
        self._listeners.append(listener)

    def save(self, location: Location) -> None:
        self.own = [place for place in self.own if place.name != location.name]
        self._changed([location, *self.own])

    def forget(self, name: str) -> None:
        self._changed([place for place in self.own if place.name != name])

    def _changed(self, own: list[Location]) -> None:
        self.own = own
        self._rebuild()
        for listener in self._listeners:
            listener()


class LocationInput(QWidget):
    changed = Signal()

    def __init__(self, saved: SavedPlaces, title: str):
        super().__init__()
        self._saved = saved
        self._location: Location | None = None
        self._matches: dict[str, Place] = {}

        self.title = QLabel(title)
        self.kind = QComboBox()
        for entry in Entry:
            self.kind.addItem(entry.value, entry)
        self.kind.setAccessibleName("How to enter the location")
        self.edit = QLineEdit()
        self.title.setBuddy(self.edit)
        self.edit.setClearButtonEnabled(True)
        self.message = QLabel()
        self.message.setWordWrap(True)
        self.star = QToolButton()
        self.star.setText("☆")
        self.star.setAccessibleName("Save or forget this location")
        self.star.setToolTip("Save this location under a name")
        self.star.clicked.connect(self._star_menu)

        self._model = QStringListModel(self)
        self._completer = QCompleter(self._model, self)
        # The model already holds only matches, in the best order.
        self._completer.setCompletionMode(QCompleter.CompletionMode.UnfilteredPopupCompletion)
        self._completer.setMaxVisibleItems(12)
        self._completer.activated.connect(self._choose)
        self._completer.highlighted.connect(self._highlighted)

        layout = QGridLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.title, 0, 0)
        layout.addWidget(self.kind, 0, 1, 1, 2)
        layout.addWidget(self.edit, 1, 0, 1, 2)
        layout.addWidget(self.star, 1, 2)
        layout.addWidget(self.message, 2, 0, 1, 3)
        layout.setColumnStretch(0, 1)

        self.kind.currentIndexChanged.connect(self._kind_changed)
        self.edit.textEdited.connect(self._typed)
        self.edit.textChanged.connect(self._cleared)
        self.edit.returnPressed.connect(self._return_pressed)
        saved.on_change(self._show)
        self._kind_changed()

    @property
    def entry(self) -> Entry:
        return self.kind.currentData()

    def location(self) -> Location | None:
        return self._location

    def set_location(self, location: Location | None, entry: Entry | None = None) -> None:
        self._location = location
        if entry is not None:
            with QSignalBlocker(self.kind):
                self.kind.setCurrentIndex(self.kind.findData(entry))
        self._kind_changed()
        self.changed.emit()

    def _kind_changed(self) -> None:
        """Show the same location in the chosen form."""
        entry = self.entry
        self._suggest([])
        self.edit.setCompleter(self._completer if entry is Entry.PLACE else None)
        self.edit.setPlaceholderText(_HINTS[entry])
        text = ""
        if self._location is not None:
            place = self._location
            if entry is Entry.GRID:
                text = format_grid(place)
            elif entry is Entry.COORDINATES:
                text = f"{place.latitude:.4f}, {place.longitude:.4f}"
            else:
                text = place.name or format_coordinates(place)
        with QSignalBlocker(self.edit):
            self.edit.setText(text)
        self._show()

    def _typed(self, text: str) -> None:
        self._set(*self._understand(text))

    def _cleared(self, text: str) -> None:
        if not text and self._location is not None:  # the clear button
            self._suggest([])
            self._set(None, "")

    def _choose(self, label: str) -> None:
        place = self._matches.get(label)
        if place is not None:
            with QSignalBlocker(self.edit):
                self.edit.setText(label)
            self._set(place.location, "")

    def _highlighted(self, text: str) -> None:
        """Qt has put this text in the box, so it must be the location used."""
        place = self._matches.get(text) or self._saved.places.exact(text)
        self._set(place and place.location, "" if place else _CHOOSE)

    def _return_pressed(self) -> None:
        """Enter takes the first suggestion."""
        waiting = self._location is None and self.edit.text().strip() and self._matches
        if self.entry is Entry.PLACE and waiting:
            self._completer.popup().hide()
            self._choose(next(iter(self._matches)))

    def _understand(self, text: str) -> tuple[Location | None, str]:
        """The location, or None and what is wrong."""
        self._suggest([])
        if not text.strip():
            return None, ""
        try:
            if self.entry is Entry.GRID:
                return parse_grid(text), ""
            if self.entry is Entry.COORDINATES:
                return parse_coordinates(text), ""
        except ValueError as error:
            return None, str(error)

        places = self._saved.places
        self._suggest(places.search(text))
        exact = places.exact(text)
        if exact is not None:
            return exact.location, ""
        if self._matches:
            return None, _CHOOSE
        # A grid square or coordinates typed here are clear enough to accept.
        for parse in (parse_grid, parse_coordinates):
            try:
                return parse(text), ""
            except ValueError:
                pass
        return None, "No such place. Try a grid square or coordinates"

    def _suggest(self, places: list[Place]) -> None:
        self._matches = {place.label: place for place in places}
        self._model.setStringList(list(self._matches))

    def _set(self, location: Location | None, problem: str) -> None:
        self._location = location
        self._show(problem)
        self.changed.emit()

    def _show(self, problem: str = "") -> None:
        place = self._location
        if place is None:
            self.message.setText(problem or "Enter a location")
        else:
            self.message.setText(f"{format_coordinates(place)}   {format_grid(place)}")
        self.star.setEnabled(place is not None)
        self.star.setText("★" if place in self._saved.own else "☆")

    def _star_menu(self) -> None:
        place = self._location
        if place is None:
            return
        if place not in self._saved.own:
            self._save(place)
            return
        menu = QMenu(self)
        rename = menu.addAction("Save under another name…")
        forget = menu.addAction(f"Forget {place.name}")
        chosen = menu.exec(self.star.mapToGlobal(self.star.rect().bottomLeft()))
        if chosen is rename:
            self._save(place)
        elif chosen is forget:
            self._saved.forget(place.name)

    def _save(self, place: Location) -> None:
        name, accepted = QInputDialog.getText(
            self, "Save location", "Name:", QLineEdit.EchoMode.Normal, place.name
        )
        name = " ".join(name.split())
        if accepted and plain(name):
            location = Location(place.latitude, place.longitude, name)
            self._saved.save(location)
            self.set_location(location)
            if self.entry is not Entry.PLACE:
                self.edit.setFocus(Qt.FocusReason.OtherFocusReason)
