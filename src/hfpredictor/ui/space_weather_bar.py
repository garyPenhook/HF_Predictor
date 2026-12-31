"""Today's space weather, kept apart from the prediction."""

import threading
from collections.abc import Callable
from datetime import datetime

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QGridLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QWidget,
)

from hfpredictor.data.glotec import USUAL_FLUX, IonosphereMap, fetch_ionosphere
from hfpredictor.data.space_weather import WORDS, SpaceWeather, fetch_space_weather

REFRESH_MS = 15 * 60 * 1000


class SpaceWeatherBar(QWidget):
    changed = Signal()  # the "keep updated" choice
    ionosphere = Signal(object)  # a new IonosphereMap
    # These carry the outcomes to the main thread, the weather first.
    _done = Signal(object)
    _map_done = Signal(object)

    def __init__(
        self,
        clock: Callable[[], datetime],
        fetch: Callable[[], SpaceWeather] = fetch_space_weather,
        fetch_map: Callable[[float], IonosphereMap] = fetch_ionosphere,
    ):
        super().__init__()
        self._clock = clock
        self._fetch = fetch
        self._fetch_map = fetch_map
        self._weather: SpaceWeather | None = None
        self._problem = ""
        self._map_problem = ""
        self._busy = False

        title = QLabel("Space weather now")
        font = title.font()
        font.setBold(True)
        title.setFont(font)
        self.values = QLabel()
        self.values.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.advice = QLabel()
        self.advice.setWordWrap(True)
        self.advice.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.keep = QCheckBox("Keep updated (10 MB an hour)")
        self.keep.setToolTip("Fetch from NOAA every 15 minutes, also when the program starts")
        self.button = QPushButton("Get from NOAA")
        self.button.setToolTip("Space weather, and the ionosphere map for the MUF now")

        # Two lines, scrolling if needed, so that news never resizes the window.
        news = QScrollArea()
        news.setWidget(self.advice)
        news.setWidgetResizable(True)
        news.setFrameShape(QFrame.Shape.NoFrame)
        news.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        news.setFixedHeight(2 * self.fontMetrics().lineSpacing() + 4)

        layout = QGridLayout(self)
        layout.setContentsMargins(11, 6, 11, 0)
        layout.setVerticalSpacing(2)
        layout.addWidget(title, 0, 0)
        layout.addWidget(self.values, 0, 1)
        layout.addWidget(self.keep, 0, 2)
        layout.addWidget(self.button, 0, 3)
        layout.addWidget(news, 1, 0, 1, 4)
        layout.setColumnStretch(1, 1)

        self._timer = QTimer(self, interval=REFRESH_MS)
        self._timer.timeout.connect(self.refresh)
        self._done.connect(self._weather_came)
        self._map_done.connect(self._map_came)
        self.button.clicked.connect(self.refresh)
        self.keep.toggled.connect(self._keep_changed)
        self.show_state()

    def refresh(self) -> None:
        if self._busy:
            return
        self._busy = True
        self.button.setEnabled(False)
        self.button.setText("Getting…")
        flux = self._weather.solar_flux if self._weather else USUAL_FLUX
        threading.Thread(target=self._work, args=(flux,), daemon=True).start()

    def stop(self) -> None:
        self._timer.stop()

    def show_state(self) -> None:
        """Called every so often too, because the numbers grow old."""
        weather, now = self._weather, self._clock()
        advice = [text for text in (self._problem, self._map_problem) if text]
        if weather is None:
            self.values.setText("Not fetched")
        else:
            levels_old = weather.levels_are_old(now)
            self.values.setText(
                f"Solar flux {weather.solar_flux}   A {weather.a_index}   "
                f"K {weather.k_index:.1f}   ({_time(weather.issued, weather.is_old(now))})   "
                f"Blackout: {WORDS[weather.blackout]}   "
                f"Storm: {WORDS[weather.storm]}   "
                f"({_time(weather.levels_time, levels_old)})"
            )
            self.values.setToolTip(
                f"Flux, A and K: {weather.issued:%Y-%m-%d %H:%M} UTC\n"
                f"Blackout and storm: {weather.levels_time:%Y-%m-%d %H:%M} UTC"
            )
            if levels_old:
                # A past blackout must not look like a present one.
                advice.append("The blackout and storm levels are old. Get them again.")
            else:
                news = [f"⚠ {warning}" for warning in weather.warnings()]
                if weather.forecast():
                    news.append(weather.forecast())
                if news:
                    news.append("The chart shows a typical day of the month, without this.")
                advice += news
        self.advice.setText("  ".join(advice))

    def _keep_changed(self, keep: bool) -> None:
        if keep:
            self._timer.start()
            self.refresh()
        else:
            self._timer.stop()
        self.changed.emit()

    def _work(self, flux: float) -> None:
        try:
            weather: object = self._fetch()
            flux = weather.solar_flux
        except Exception as error:  # shown to the user
            weather = error
        try:
            self._done.emit(weather)  # a slow map must not hold back a blackout warning
            try:
                found: object = self._fetch_map(flux)
            except Exception as error:  # shown to the user
                found = error
            self._map_done.emit(found)
        except RuntimeError:
            pass  # the window has gone

    def _weather_came(self, outcome: object) -> None:
        if isinstance(outcome, SpaceWeather):
            self._weather, self._problem = outcome, ""
        else:
            kept = " The numbers shown are the last ones fetched." if self._weather else ""
            self._problem = f"NOAA could not be read: {outcome}.{kept}"
        self.show_state()

    def _map_came(self, found: object) -> None:
        self._busy = False
        self.button.setEnabled(True)
        self.button.setText("Get from NOAA")
        self._map_problem = ""
        if not isinstance(found, IonosphereMap):
            self._map_problem = f"The MUF now could not be fetched: {found}."
        elif found.is_old(self._clock()):
            self._map_problem = (
                f"No MUF now: NOAA's newest map is from {found.time:%Y-%m-%d %H:%M} UTC. "
                "If that is right, check this computer's clock."
            )
        else:
            self.ionosphere.emit(found)
        self.show_state()


def _time(when: datetime, old: bool) -> str:
    return "old" if old else f"{when:%H:%M} UTC"
