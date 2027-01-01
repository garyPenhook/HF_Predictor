"""Fetching and explaining the reports of signals really heard."""

import threading
from collections.abc import Callable
from datetime import date, datetime, timedelta

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QHBoxLayout, QLabel, QPushButton, QWidget

from hfpredictor.data.heard import KEEP_DAYS, Heard, HeardDay, HeardStore, covers, utc_day
from hfpredictor.model.circuit import CircuitRequest
from hfpredictor.model.location import place_name

BUTTON = "Get heard reports"


class HeardBar(QWidget):
    changed = Signal()  # other reports than before
    _done = Signal(object, object)  # days or None, and a problem or None

    def __init__(self, store: HeardStore, clock: Callable[[], datetime]):
        super().__init__()
        self._store = store
        self._clock = clock
        self._days: list[HeardDay] = []
        self._problem = ""
        self._busy = False
        self.button = QPushButton(BUTTON)
        self.button.setToolTip(
            "From the Reverse Beacon Network: Morse signals that its receivers heard on the "
            "last three days. About 5 MB for each day, up to 12 MB in a contest."
        )
        self.text = QLabel()
        self.text.setWordWrap(True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.button)
        layout.addWidget(self.text, 1)
        self.button.clicked.connect(self.refresh)
        self._done.connect(self._finished)
        # Reading the reports of earlier fetches takes a moment too.
        self._start(lambda today: (store.load(today), None))

    def refresh(self) -> None:
        if not self._busy:
            self.button.setText("Getting…")
            self._start(self._store.update)

    def _start(self, work: Callable[[date], tuple]) -> None:
        self._busy = True
        self.button.setEnabled(False)
        today = utc_day(self._clock())
        threading.Thread(target=self._run, args=(work, today), daemon=True).start()

    def _run(self, work: Callable[[date], tuple], today: date) -> None:
        try:
            outcome = work(today)
        except Exception as error:  # shown to the user
            outcome = (None, error)
        try:
            self._done.emit(*outcome)
        except RuntimeError:
            pass  # the window has gone

    def _finished(self, days: list[HeardDay] | None, problem: Exception | None) -> None:
        self._busy = False
        self.button.setEnabled(True)
        self.button.setText(BUTTON)
        if days is not None:
            self._days = days
        self._problem = f" Not all could be fetched: {problem}." if problem else ""
        self.changed.emit()

    def on_path(self, request: CircuitRequest | None) -> Heard | None:
        """What to mark on the chart, and say why if there is nothing."""
        now = self._clock()
        oldest = utc_day(now) - timedelta(days=KEEP_DAYS)
        days = [found for found in self._days if found.day >= oldest]
        heard = None
        if not days:
            text = "Compare with signals really heard on this path in the last days."
        elif request is None:
            text = ""
        elif (request.year, request.month) != (now.year, now.month):
            text = "Heard lately: shown only with the prediction for this month."
        elif request.long_path:
            text = "Heard lately: not shown for the long path. Reports do not say which way."
        elif not covers(request.bands):
            text = "Heard lately: the reports are only for the amateur bands."
        else:
            heard = self._store.on_path(days, request.transmitter, request.receiver, request.bands)
            if heard is None:
                text = "Heard lately: these ends are too near each other to tell."
            elif heard.counts:
                text = (
                    "Lines under the numbers: Morse heard between these areas. A full line is "
                    f"all {len(days)} days ({_dates(days)}). No line does not mean closed."
                )
            else:
                text = (
                    f"No reports between these areas ({_dates(days)}){_why(heard, request)}. "
                    "That does not mean closed."
                )
        self.text.setText(text + self._problem)
        return heard


def _why(heard: Heard, request: CircuitRequest) -> str:
    """The reason for no reports, if it is that nobody was there to hear any."""
    if not heard.remote:
        return ""
    if len(heard.remote) > 1:
        return ": no receiver near either end"
    ((end, km, grid),) = heard.remote
    place = (request.transmitter, request.receiver)[end]
    return (
        f": no receiver near {place_name(place)}, the nearest is {km:,.0f} km "
        f"({km / 1.609344:,.0f} miles) away in {grid}"
    )


def _dates(days: list[HeardDay]) -> str:
    return ", ".join(f"{found.day:%m-%d}" for found in days) + " UTC"
