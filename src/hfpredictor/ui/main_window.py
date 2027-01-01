"""The program's window."""

import calendar
import os
import shutil
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from hfpredictor import __version__
from hfpredictor.data.glotec import IonosphereMap, fetch_ionosphere
from hfpredictor.data.heard import HeardStore
from hfpredictor.data.places import Place
from hfpredictor.data.space_weather import SpaceWeather, fetch_space_weather
from hfpredictor.data.sunspots import SunspotTable, load_sunspots, update_sunspots
from hfpredictor.engine.runner import EngineError
from hfpredictor.model.circuit import CircuitRequest, CircuitResult, Usability
from hfpredictor.model.location import Location, format_coordinates
from hfpredictor.model.muf_now import muf_now
from hfpredictor.service.predictor import Answer, LatestOnly
from hfpredictor.ui.charts import BandChart, Metric, MufChart, Swatch, too_weak
from hfpredictor.ui.choice_button import ChoiceButton
from hfpredictor.ui.coverage_tab import CoverageTab, MapWork
from hfpredictor.ui.group_tab import GroupTab
from hfpredictor.ui.guide import GuideWindow
from hfpredictor.ui.heard_bar import HeardBar
from hfpredictor.ui.inputs import (
    InputPanel,
    Listener,
    location_from_state,
    location_to_state,
)
from hfpredictor.ui.location_input import SavedPlaces
from hfpredictor.ui.save_dialog import ask_save_name
from hfpredictor.ui.settings_store import SettingsStore
from hfpredictor.ui.space_weather_bar import SpaceWeatherBar

TITLE = "HF Predictor"
TYPING_PAUSE_MS = 300
SAVE_PAUSE_MS = 2000

Work = Callable[[CircuitRequest, threading.Event], CircuitResult]


class MainWindow(QMainWindow):
    _answered = Signal(object)  # carries an answer to the main thread
    _sunspots_done = Signal(object)

    def __init__(
        self,
        work: Work,
        places: list[Place],
        store: SettingsStore,
        sunspot_file: Path,
        update: Callable[[Path], SunspotTable] = update_sunspots,
        map_work: MapWork | None = None,
        heard: HeardStore | None = None,
        fetch_weather: Callable[[], SpaceWeather] = fetch_space_weather,
        fetch_map: Callable[[float], IonosphereMap] = fetch_ionosphere,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ):
        super().__init__()
        self.setWindowTitle(TITLE)
        self._store = store
        self._sunspot_file = sunspot_file
        self._update = update
        self._clock = clock
        self._failed_job: Path | None = None
        self._today = clock().date()
        state = store.load()

        self.saved = SavedPlaces(places, _saved_locations(state.get("saved")))
        self.inputs = InputPanel(self.saved, load_sunspots(sunspot_file), clock)
        self.chart = BandChart()
        self.muf_chart = MufChart()
        self.space_weather = SpaceWeatherBar(clock, fetch_weather, fetch_map)
        self._ionosphere: list[IonosphereMap] = []  # the last day, oldest first
        self.heard = HeardBar(heard, clock) if heard is not None else None
        self.coverage: CoverageTab | None = None
        self._guide: GuideWindow | None = None
        self._workers = max(1, (os.cpu_count() or 2) - 1)
        self.group = GroupTab(self.inputs, work, self._workers)
        self._arrange(map_work)

        self._service = LatestOnly(work, self._answered.emit)
        self._pause = QTimer(self, singleShot=True, interval=TYPING_PAUSE_MS)
        self._save_pause = QTimer(self, singleShot=True, interval=SAVE_PAUSE_MS)
        self._minute = QTimer(self, interval=20_000)

        self._pause.timeout.connect(self.calculate)
        self._save_pause.timeout.connect(self._save)
        self._minute.timeout.connect(self._clock_moved)
        self._answered.connect(self._show_answer)
        self._sunspots_done.connect(self._sunspots_updated)
        self.inputs.changed.connect(self._inputs_changed)
        self.inputs.update_sunspots.connect(self._start_update)
        self.saved.on_change(self._save_pause.start)
        self.space_weather.changed.connect(self._save_pause.start)
        self.space_weather.ionosphere.connect(self._add_ionosphere)
        if self.heard is not None:
            self.heard.changed.connect(self._show_heard)
        if self.coverage is not None:
            self.coverage.changed.connect(self._save_pause.start)
        self.group.changed.connect(self._save_pause.start)
        self.group.opened.connect(self._open_path)
        self.chart.selected.connect(lambda hour, band: self._show_selection())

        if isinstance(state.get("inputs"), dict):
            self.inputs.restore(state["inputs"])
        if self.coverage is not None:
            self.coverage.restore(state.get("coverage"))
        self.group.restore(state.get("groups"))
        self._show_listener()
        self.resize(1180, 780)
        if isinstance(state.get("size"), list) and len(state["size"]) == 2:
            width, height = state["size"]
            if all(isinstance(v, int) and 300 <= v <= 10_000 for v in (width, height)):
                self.resize(width, height)
        self._clock_moved()
        self.chart.selection = (self.chart.now_hour, 0)
        self._minute.start()
        self.space_weather.keep.setChecked(state.get("space_weather") is True)
        self._inputs_changed()

    # Layout

    def _arrange(self, map_work: MapWork | None) -> None:
        self.ham_button = ChoiceButton("Ham")
        self.swl_button = ChoiceButton("SWL")
        self.swl_button.setToolTip("Shortwave listener")
        self._listeners = QButtonGroup(self)
        top = QHBoxLayout()
        for button, listener in (
            (self.ham_button, Listener.HAM),
            (self.swl_button, Listener.SWL),
        ):
            self._listeners.addButton(button)
            top.addWidget(button)
            button.clicked.connect(lambda _=False, who=listener: self.inputs.set_listener(who))

        scroll = QScrollArea()
        scroll.setWidget(self.inputs)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(self.inputs.minimumSizeHint().width() + 24)
        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.addLayout(top)
        left_layout.addWidget(scroll, 1)

        self.tabs = QTabWidget()
        circuit = QScrollArea()  # scrolls only on small screens
        circuit.setWidget(self._circuit_tab())
        circuit.setWidgetResizable(True)
        circuit.setFrameShape(QFrame.Shape.NoFrame)
        # Keep the tab's own background, against which the legend was chosen.
        circuit.viewport().setAutoFillBackground(False)
        circuit.widget().setAutoFillBackground(False)
        self.tabs.addTab(circuit, "Circuit")
        if map_work is not None:
            self.coverage = CoverageTab(self.inputs, map_work, self._workers)
            self.tabs.addTab(self.coverage, "Coverage map")
        self.tabs.addTab(self.group, "Group chart")
        self.guide_button = QPushButton("Guide")
        self.guide_button.clicked.connect(self._show_guide)
        self.version = QLabel(f"Version {__version__}")
        corner = QWidget()
        beside = QHBoxLayout(corner)
        beside.setContentsMargins(0, 0, 0, 0)
        beside.addWidget(self.version)
        beside.addWidget(self.guide_button)
        self.tabs.setCornerWidget(corner)
        splitter = QSplitter()
        splitter.addWidget(left)
        splitter.addWidget(self.tabs)
        splitter.setStretchFactor(1, 1)
        splitter.setChildrenCollapsible(False)
        whole = QWidget()
        layout = QVBoxLayout(whole)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.space_weather)
        layout.addWidget(splitter, 1)
        self.setCentralWidget(whole)

    def _circuit_tab(self) -> QWidget:
        self.heading = QLabel()
        self.heading.setWordWrap(True)
        font = self.heading.font()
        font.setPointSizeF(font.pointSizeF() * 1.25)
        font.setBold(True)
        self.heading.setFont(font)
        self.details = QLabel()
        self.details.setWordWrap(True)
        self.status = QLabel()
        self.status.setWordWrap(True)
        self.report_button = QPushButton("Save problem report…")
        self.report_button.hide()
        self.report_button.clicked.connect(self._save_report)
        status_row = QHBoxLayout()
        status_row.addWidget(self.status, 1)
        status_row.addWidget(self.report_button)

        metrics = QHBoxLayout()
        self.metric_buttons = {}
        group = QButtonGroup(self)
        for metric in Metric:
            button = ChoiceButton(metric.value)
            button.setToolTip(f"Show {metric.value.lower()} in {metric.unit}")
            button.clicked.connect(lambda _=False, chosen=metric: self._set_metric(chosen))
            group.addButton(button)
            metrics.addWidget(button)
            self.metric_buttons[metric] = button
        self.metric_buttons[Metric.SNR].setChecked(True)
        self.unit = QLabel()
        metrics.addSpacing(8)
        self.unit.setWordWrap(True)
        metrics.addWidget(self.unit, 1)

        self.legend = {}
        legend = QHBoxLayout()
        self._swatches = {level: Swatch(level) for level in Usability}
        for level in Usability:
            self.legend[level] = QLabel()
            legend.addWidget(self._swatches[level])
            legend.addWidget(self.legend[level])
            legend.addSpacing(10)
        legend.addStretch(1)
        muf_legend = QHBoxLayout()
        for kind, text in (
            ("line", "Maximum usable frequency (MUF)"),
            ("marker", "Best band, where one is good or marginal"),
        ):
            muf_legend.addWidget(Swatch(kind))
            muf_legend.addWidget(QLabel(text))
            muf_legend.addSpacing(10)
        self._live_swatch, self.live = Swatch("live"), QLabel()
        self.live.setToolTip(
            "From NOAA's live map of the ionosphere, for this path. VOACAP's MUF is the "
            "middle value for the month. Differences under about 15% mean little."
        )
        muf_legend.addWidget(self._live_swatch)
        self.live.setWordWrap(True)  # so that it never widens the window
        muf_legend.addWidget(self.live, 1)
        self._live_swatch.hide()

        self.selection_title = QLabel()
        title_font = self.selection_title.font()
        title_font.setBold(True)
        self.selection_title.setFont(title_font)
        self.best_now = QLabel()
        self.values = {}
        numbers = QGridLayout()
        numbers.addWidget(self.selection_title, 0, 0, 1, 6)
        numbers.addWidget(self.best_now, 0, 6, 1, 4, Qt.AlignmentFlag.AlignRight)
        for index, name in enumerate(
            ("Signal to noise", "Reliability", "Signal", "Noise", "MUF",
             "Takeoff angle", "Path mode", "Transmit gain", "Receive gain", "MUF days")
        ):  # fmt: skip
            caption, value = QLabel(name), QLabel("–")
            small, strong = caption.font(), value.font()
            small.setPointSizeF(small.pointSizeF() * 0.85)
            strong.setBold(True)
            caption.setFont(small)
            value.setFont(strong)
            value.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            row, column = divmod(index, 5)
            numbers.addWidget(caption, 1 + row * 2, column * 2, 1, 2)
            numbers.addWidget(value, 2 + row * 2, column * 2, 1, 2)
            self.values[name] = value

        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.addWidget(self.heading)
        layout.addWidget(self.details)
        layout.addLayout(status_row)
        layout.addLayout(metrics)
        layout.addWidget(self.chart, 3)
        layout.addLayout(legend)
        if self.heard is not None:
            layout.addWidget(self.heard)
        layout.addLayout(muf_legend)
        layout.addWidget(self.muf_chart, 1)
        layout.addLayout(numbers)
        return tab

    def _show_guide(self) -> None:
        """Beside the program, not in front of it, so that both can be used."""
        if self._guide is None:
            self._guide = GuideWindow()
        self._guide.show()
        self._guide.raise_()
        self._guide.activateWindow()

    def _show_listener(self) -> None:
        swl = self.inputs.listener is Listener.SWL
        (self.swl_button if swl else self.ham_button).setChecked(True)

    def _open_path(self, state: dict) -> None:
        """A path of the group chart, to look at closely."""
        self.inputs.open_path(state)
        self._show_listener()
        self.tabs.setCurrentIndex(0)

    # Predicting

    def _inputs_changed(self) -> None:
        """Whatever is shown is now out of date, until the next answer."""
        self._service.cancel()
        self._failed_job = None
        self.report_button.hide()
        self._set_stale(True)
        self.status.setText("Out of date" if self.chart.result else "")
        self._pause.start()
        self._save_pause.start()

    def calculate(self) -> None:
        self._pause.stop()
        try:
            request = self.inputs.request()
        except ValueError as problem:
            old = " The chart is out of date." if self.chart.result else ""
            self.status.setText(f"{problem}.{old}")
            return
        if self.chart.result is not None and self.chart.result.request == request:
            self._set_stale(False)
            self.status.setText("")
            return
        self.status.setText("Calculating…")
        self._service.submit(request)

    def _show_answer(self, answer: Answer[CircuitResult]) -> None:
        if answer.number != self._service.number:
            return  # replaced while it was on its way here
        if answer.error is not None:
            first_line = str(answer.error).splitlines()[0] if str(answer.error) else "unknown"
            self.status.setText(f"No prediction. {first_line}")
            if isinstance(answer.error, EngineError):
                self._failed_job = answer.error.job_dir
            self.report_button.setVisible(self._failed_job is not None)
            return
        first = self.chart.result is None
        self.chart.set_result(answer.result)
        best = answer.result.best_band(self.chart.now_hour)
        if first and best is not None:
            self.chart.selection = (self.chart.now_hour, best)
        self.muf_chart.set_result(answer.result)
        self._show_live()
        self._show_heard()
        self._set_stale(False)
        self.status.setText("")
        self._show_result()

    def _set_stale(self, stale: bool) -> None:
        self.chart.set_stale(stale)
        self.muf_chart.set_stale(stale)
        for label in (self.live, self.heading, self.details, self.selection_title, self.best_now,
                      *self.values.values()):  # fmt: skip
            label.setEnabled(not stale)

    def _show_heard(self) -> None:
        """Mark the reports for the path on screen."""
        if self.heard is not None:
            result = self.chart.result
            self.chart.set_heard(self.heard.on_path(result.request if result else None))
            self._show_selection()

    def _add_ionosphere(self, found: IonosphereMap) -> None:
        if not self._ionosphere or found.time > self._ionosphere[-1].time:
            self._ionosphere.append(found)
        self._show_live()

    def _show_live(self) -> None:
        """Today's MUF for the path on screen. It must vanish when it is old."""
        now, result = self._clock(), self.chart.result
        self._ionosphere = [one for one in self._ionosphere if now - one.time < timedelta(days=1)]
        points = []
        # Beside the prediction for another month it would mislead.
        if self._ionosphere and result is not None and not self._ionosphere[-1].is_old(now):
            ask = result.request
            if (ask.year, ask.month) == (now.year, now.month):
                points = [
                    muf_now(one, ask.transmitter, ask.receiver, ask.long_path, ask.minimum_angle)
                    for one in self._ionosphere
                ]
        self.muf_chart.set_live(points)
        self._live_swatch.setVisible(bool(points))
        text = ""
        if points:
            text = f"MUF now {points[-1].frequency:.1f} MHz ({points[-1].time:%H:%M} UTC)"
            if not points[-1].measured:
                text += ", few measurements there"
        self.live.setText(text)

    def _show_result(self) -> None:
        result = self.chart.result
        request = result.request
        path = "long path" if request.long_path else "short path"
        self.heading.setText(f"{_name(request.transmitter)} → {_name(request.receiver)}")
        self.details.setText(
            f"Monthly median prediction, {calendar.month_name[request.month]} {request.year}. "
            f"{result.distance_km:,.0f} km ({result.distance_km / 1.609344:,.0f} miles), {path}. "
            f"Beam {result.bearing:.0f}°, and {result.return_bearing:.0f}° from the other end.\n"
            f"Needs {request.required_snr:g} dB in 1 Hz. {request.power_kw * 1000:,g} W, "
            f"noise -{request.noise:g} dBW, lowest angle {request.minimum_angle:g}°, "
            f"sunspots {request.sunspots:g}, VOACAP method {request.method}."
        )
        good = request.required_reliability
        self.legend[Usability.GOOD].setText(f"Good: works on {good:g}% of days or more")
        self.legend[Usability.MARGINAL].setText(f"Marginal: 50% to {good:g}%")
        self.legend[Usability.UNLIKELY].setText(f"Unlikely: under {min(good, 50):g}%")
        # With a limit of 50% or less there is nothing between good and unlikely.
        self.legend[Usability.MARGINAL].setVisible(good > 50)
        self._swatches[Usability.MARGINAL].setVisible(good > 50)
        self._set_metric(self.chart.shown)
        self._show_selection()

    def _set_metric(self, metric: Metric) -> None:
        self.chart.set_metric(metric)
        self.unit.setText(f"Numbers in {metric.unit}, hours in UTC")

    def _show_selection(self) -> None:
        result = self.chart.result
        if result is None:
            return
        hour, band = self.chart.selection
        cell, details = result.cells[hour][band], result.request.bands[band]
        level = cell.usability(result.request.required_reliability).value
        heard = self.chart.heard_text(hour, band)
        self.selection_title.setText(
            f"{details.name} ({details.frequency:g} MHz) at {hour:02d} UTC: {level}"
            + (f", {heard}" if heard else "")
        )
        best = result.best_band(self.chart.now_hour)
        name = result.request.bands[best].name if best is not None else "none"
        self.best_now.setText(f"Best band at {self.chart.now_hour:02d} UTC: {name}")
        for name, text in {
            "Signal to noise": f"{too_weak(Metric.SNR.text(cell))} dB in 1 Hz",
            "Reliability": f"{cell.reliability * 100:.0f}% of days",
            "Signal": f"{too_weak(Metric.SIGNAL.text(cell))} dBW",
            "Noise": f"{cell.noise:g} dBW in 1 Hz",
            "MUF": f"{result.muf[hour]:g} MHz",
            "Takeoff angle": f"{cell.angle:g}°",
            "Path mode": cell.mode,
            "Transmit gain": f"{cell.transmit_gain:g} dBi",
            "Receive gain": f"{cell.receive_gain:g} dBi",
            "MUF days": f"{cell.muf_days * 100:.0f}% of days",
        }.items():
            self.values[name].setText(text)

    def _clock_moved(self) -> None:
        now = self._clock()
        hour = now.hour
        self.chart.set_now(hour)
        self.muf_chart.set_now(hour)
        self.space_weather.show_state()
        self._show_live()
        if now.date() != self._today:  # reports grow old by the day
            self._today = now.date()
            self._show_heard()
        if self.coverage is not None:
            self.coverage.set_now(hour)
        self.group.set_now(now)
        self._show_selection()

    def _save_report(self) -> None:
        if self._failed_job is None:
            return
        chosen = ask_save_name(
            self, "Save problem report", "hf-predictor-problem.zip", "Zip (*.zip)"
        )
        if not chosen:
            return
        try:
            shutil.make_archive(chosen.removesuffix(".zip"), "zip", self._failed_job)
        except OSError as error:
            QMessageBox.warning(self, TITLE, f"The report could not be saved: {error}")

    # Sunspots

    def _start_update(self) -> None:
        self.inputs.update_button.setEnabled(False)
        self.inputs.update_button.setText("Updating…")
        threading.Thread(target=self._fetch_sunspots, daemon=True).start()

    def _fetch_sunspots(self) -> None:
        try:
            outcome: object = self._update(self._sunspot_file)
        except Exception as error:  # shown to the user
            outcome = error
        try:
            self._sunspots_done.emit(outcome)
        except RuntimeError:
            pass  # the window has gone

    def _sunspots_updated(self, outcome: object) -> None:
        self.inputs.update_button.setEnabled(True)
        if isinstance(outcome, SunspotTable):
            self.inputs.update_button.setText("Update from NOAA")
            self.inputs.set_sunspots(outcome)
        else:
            self.inputs.update_button.setText("Update failed. Try again")
            self.inputs.update_button.setToolTip(f"The old numbers are still in use. {outcome}")

    # Keeping

    def _save(self) -> None:
        self._save_pause.stop()
        try:
            self._store.save(
                {
                    "inputs": self.inputs.state(),
                    "saved": [location_to_state(place) for place in self.saved.own],
                    "coverage": self.coverage.state() if self.coverage else None,
                    "groups": self.group.state(),
                    "space_weather": self.space_weather.keep.isChecked(),
                    "size": [self.width(), self.height()],
                }
            )
        except OSError as error:
            self.statusBar().showMessage(f"Settings could not be saved: {error}", 10_000)

    def closeEvent(self, event) -> None:
        self._pause.stop()
        self._minute.stop()
        self.space_weather.stop()
        if self._guide is not None:
            self._guide.close()  # an open window would keep the program running
        self._save()
        if self.coverage is not None:
            self.coverage.close_service()
        self.group.close_service()
        self._service.close()
        super().closeEvent(event)


def _name(location: Location) -> str:
    return location.name or format_coordinates(location)


def _saved_locations(saved: object) -> list[Location]:
    found = []
    for state in saved if isinstance(saved, list) else []:
        try:
            found.append(location_from_state(state))
        except (KeyError, TypeError, ValueError):
            continue
    return found
