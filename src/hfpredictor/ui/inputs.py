"""The left panel: everything that goes into a prediction."""

import calendar
import enum
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime

from PySide6.QtCore import QEvent, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from hfpredictor.data.sunspots import SCALES, SunspotTable
from hfpredictor.model.circuit import (
    BROADCAST_BANDS,
    HAM_BANDS,
    MAX_FREQUENCIES,
    MODES,
    Antenna,
    AntennaKind,
    Band,
    CircuitRequest,
    Ground,
)
from hfpredictor.model.coverage import DIRECTIONAL, Direction, MapRequest
from hfpredictor.model.location import Location, initial_bearing
from hfpredictor.ui.antenna_input import AntennaInput
from hfpredictor.ui.location_input import Entry, LocationInput, SavedPlaces


class Listener(enum.Enum):
    HAM = "Ham"
    SWL = "SWL"


class Frequencies(enum.Enum):
    HAM = "Ham bands"
    BROADCAST = "Broadcast bands"
    TYPED = "My own list"


def parse_frequencies(text: str) -> tuple[Band, ...]:
    numbers = [part for part in re.split(r"[,;\s]+", text.strip()) if part]
    if not numbers:
        raise ValueError("Type at least one frequency in MHz, like 9.65, 11.7")
    try:
        values = sorted({float(number) for number in numbers})
    except ValueError:
        raise ValueError("Type frequencies in MHz, like 9.65, 11.7") from None
    if len(values) > MAX_FREQUENCIES:
        raise ValueError(f"Use at most {MAX_FREQUENCIES} frequencies")
    if not all(2 <= value <= 30 for value in values):
        raise ValueError("Frequencies must be from 2 to 30 MHz")
    return tuple(Band(f"{round(value, 3):g}", round(value, 3)) for value in values)


class InputPanel(QWidget):
    changed = Signal()
    update_sunspots = Signal()

    def __init__(
        self, saved: SavedPlaces, sunspots: SunspotTable, clock: Callable[[], datetime]
    ):
        super().__init__()
        self._sunspots = sunspots
        self._loading = False
        self._other_state: dict = {}  # the inputs of the listener not shown
        self.listener = Listener.HAM

        self.start = LocationInput(saved, "From")
        self.end = LocationInput(saved, "To")
        self.swap = QPushButton("Swap ends")
        self.path = QComboBox()
        self.path.addItem("Short path", False)
        self.path.addItem("Long path", True)

        now = clock()
        self.month = QComboBox()
        self.month.addItems(list(calendar.month_name)[1:])
        self.month.setCurrentIndex(now.month - 1)
        self.year = QSpinBox(minimum=1950, maximum=2100, value=now.year)
        self.predicted = QCheckBox("Use predicted sunspots")
        self.predicted.setChecked(True)
        self.typed_sunspots = QDoubleSpinBox(minimum=0, maximum=300, value=80, decimals=1)
        self.scale = QComboBox()
        for name, value in SCALES.items():
            self.scale.addItem(name, value)
        self.sunspot_label = QLabel()
        self.sunspot_label.setWordWrap(True)
        self.update_button = QPushButton("Update from NOAA")

        self.power = QDoubleSpinBox(minimum=0.1, maximum=2_000_000, value=100, decimals=1)
        self.power.setSuffix(" W")
        self.power.setGroupSeparatorShown(True)
        self.transmit_antenna = AntennaInput("Transmitting antenna")
        self.receive_antenna = AntennaInput("Receiving antenna")

        self.radio_mode = QComboBox()
        for mode in MODES:
            self.radio_mode.addItem(mode.name, mode.required_snr)
        self.required_snr = QSpinBox(minimum=-30, maximum=99, value=24)
        self.required_snr.setSuffix(" dB in 1 Hz")
        self.bands = QComboBox()
        for choice in Frequencies:
            self.bands.addItem(choice.value, choice)
        self.typed_bands = QLineEdit()
        self.typed_bands.setPlaceholderText("MHz, like 9.65, 11.7, 15.4")

        self.noise = QSpinBox(minimum=100, maximum=200, value=145, prefix="-", suffix=" dBW")
        self.noise.setToolTip("Noise at the receiver at 3 MHz: -145 residential, -155 quiet")
        self.minimum_angle = QDoubleSpinBox(minimum=0.1, maximum=40, value=3, decimals=1)
        self.minimum_angle.setSuffix("°")
        self.minimum_angle.setToolTip("3 for most stations, 1 for a very good antenna site")
        self.reliability = QSpinBox(minimum=10, maximum=99, value=90, suffix="% of days")
        self.ground = QComboBox()
        self.ground.addItem("Average", Ground.AVERAGE)
        self.ground.addItem("Poor", Ground.POOR)

        self._arrange()
        self._connect()
        for box in [*self.findChildren(QAbstractSpinBox), *self.findChildren(QComboBox)]:
            box.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
            box.installEventFilter(self)
        self._show_choices()

    def _arrange(self) -> None:
        ends = QHBoxLayout()
        ends.addWidget(self.swap)
        ends.addWidget(self.path, 1)
        path_box = QGroupBox("Path")
        path = QVBoxLayout(path_box)
        path.addWidget(self.start)
        path.addLayout(ends)
        path.addWidget(self.end)

        self._signal_box = QGroupBox("Signal")
        self._signal = QFormLayout(self._signal_box)
        self._signal.addRow("Mode", self.radio_mode)
        self._signal.addRow("Needs", self.required_snr)
        self._signal.addRow("Power", self.power)
        self._signal.addRow("Bands", self.bands)
        self._signal.addRow(self.typed_bands)

        transmit_box = QGroupBox("Transmitting antenna")
        QVBoxLayout(transmit_box).addWidget(self.transmit_antenna)
        receive_box = QGroupBox("Receiving antenna")
        QVBoxLayout(receive_box).addWidget(self.receive_antenna)

        month_row = QHBoxLayout()
        month_row.addWidget(self.month, 1)
        month_row.addWidget(self.year)
        time_box = QGroupBox("Month and sunspots")
        self._time = QFormLayout(time_box)
        self._time.addRow(month_row)
        self._time.addRow(self.predicted)
        self._time.addRow("Sunspots", self.typed_sunspots)
        self._time.addRow("Multiply by", self.scale)
        self._time.addRow(self.sunspot_label)
        self._time.addRow(self.update_button)

        conditions_box = QGroupBox("Conditions")
        conditions = QFormLayout(conditions_box)
        conditions.addRow("Noise", self.noise)
        conditions.addRow("Lowest angle", self.minimum_angle)
        conditions.addRow("Good means", self.reliability)
        conditions.addRow("Ground", self.ground)

        layout = QVBoxLayout(self)
        for box in (
            path_box, self._signal_box, transmit_box, receive_box, time_box, conditions_box,
        ):  # fmt: skip
            layout.addWidget(box)
        layout.addStretch(1)

    def _connect(self) -> None:
        self.swap.clicked.connect(self._swap)
        self.radio_mode.currentIndexChanged.connect(self._mode_changed)
        self.update_button.clicked.connect(self.update_sunspots)
        for signal in (
            self.start.changed, self.end.changed,
            self.transmit_antenna.changed, self.receive_antenna.changed,
            self.predicted.toggled, self.typed_bands.textChanged,
            *(box.currentIndexChanged
              for box in (self.path, self.month, self.scale, self.bands, self.ground)),
            *(box.valueChanged
              for box in (self.year, self.typed_sunspots, self.power, self.required_snr,
                          self.noise, self.minimum_angle, self.reliability)),
        ):  # fmt: skip
            signal.connect(self._input_changed)

    def eventFilter(self, watched, event) -> bool:
        """Scrolling the panel must not change the value under the pointer."""
        if event.type() == QEvent.Type.Wheel and not watched.hasFocus():
            event.ignore()
            return True
        return super().eventFilter(watched, event)

    # Reading

    def request(self) -> CircuitRequest:
        """The prediction asked for. Raises ValueError with what is missing."""
        start, end = self.start.location(), self.end.location()
        if start is None or end is None:
            which = self.start if start is None else self.end
            raise ValueError(f'"{which.title.text()}" needs a location')
        month, year, sunspots = self.month_and_sunspots()
        return CircuitRequest(
            transmitter=start,
            receiver=end,
            month=month,
            year=year,
            sunspots=sunspots,
            bands=self.chosen_bands(),
            transmit_antenna=self.transmit_antenna.antenna(),
            receive_antenna=self.receive_antenna.antenna(),
            power_kw=self.power.value() / 1000,
            required_snr=self.required_snr.value(),
            noise=self.noise.value(),
            minimum_angle=self.minimum_angle.value(),
            required_reliability=self.reliability.value(),
            long_path=self.path.currentData(),
            ground=self.ground.currentData(),
        )

    def _map_ends(self, direction: Direction) -> tuple[LocationInput, LocationInput]:
        """Your end of the path, and the other one.

        A listener hears from the other side: their own end is the receiver.
        """
        if self.listener is Listener.SWL and direction is Direction.HEAR:
            return self.end, self.start
        return self.start, self.end

    def other_end(self, direction: Direction) -> Location | None:
        return self._map_ends(direction)[1].location()

    def set_other_end(self, direction: Direction, location: Location) -> None:
        """A place clicked on the map."""
        self._map_ends(direction)[1].set_location(location, Entry.COORDINATES)

    def map_request(self, direction: Direction, band: Band, hour: int) -> MapRequest:
        """One map. Raises ValueError with what is missing."""
        own, other = self._map_ends(direction)
        station = own.location()
        if station is None:
            raise ValueError(f'"{own.title.text()}" needs a location')
        month, _, sunspots = self.month_and_sunspots()
        heard = direction is Direction.HEARD
        transmit, receive = self.transmit_antenna.antenna(), self.receive_antenna.antenna()
        mine = transmit if heard else receive
        if mine.kind in DIRECTIONAL and mine.bearing is None:
            if other.location() is None:
                raise ValueError("Click the map to choose where your antenna points")
            bearing = initial_bearing(station, other.location(), self.path.currentData())
            mine = replace(mine, bearing=bearing)
        if heard:
            transmit = mine
        else:  # the engine always points distant transmitters at you
            transmit, receive = replace(transmit, bearing=None), mine
        return MapRequest(
            direction=direction,
            # The name does not affect the map.
            station=Location(station.latitude, station.longitude),
            hour=hour,
            band=band,
            month=month,
            sunspots=sunspots,
            transmit_antenna=transmit,
            receive_antenna=receive,
            power_kw=self.power.value() / 1000,
            required_snr=self.required_snr.value(),
            noise=self.noise.value(),
            minimum_angle=self.minimum_angle.value(),
            required_reliability=self.reliability.value(),
            long_path=self.path.currentData(),
            ground=self.ground.currentData(),
        )

    def chosen_bands(self) -> tuple[Band, ...]:
        return _bands(self.bands.currentData(), self.typed_bands.text())

    def month_and_sunspots(self) -> tuple[int, int, int]:
        """Month, year and sunspots used. Raises ValueError with what is missing."""
        sunspots = self._sunspot_number()
        if sunspots is None:
            raise ValueError("There is no predicted sunspot number for this month. Type one")
        used = round(sunspots * self.scale.currentData())
        return self.month.currentIndex() + 1, self.year.value(), used

    def _sunspot_number(self) -> float | None:
        if self.predicted.isChecked():
            return self._sunspots.number(self.year.value(), self.month.currentIndex() + 1)
        return self.typed_sunspots.value()

    # Changing

    def set_sunspots(self, table: SunspotTable) -> None:
        self._sunspots = table
        self._input_changed()

    def _input_changed(self) -> None:
        if not self._loading:
            self._show_choices()
            self.changed.emit()

    def _show_choices(self) -> None:
        typed = self.bands.currentData() is Frequencies.TYPED
        self._signal.setRowVisible(self.typed_bands, typed)
        self._time.setRowVisible(self.typed_sunspots, not self.predicted.isChecked())
        number = self._sunspot_number()
        if number is None:
            text = "No prediction for this month"
        else:
            text = f"Sunspots: {number:.0f} ({number * self.scale.currentData():.0f} used)"
        self.sunspot_label.setText(f"{text}\nPredictions of {self._sunspots.retrieved}")
        ham = self.listener is Listener.HAM
        self.start.title.setText("From" if ham else "Broadcaster")
        self.end.title.setText("To" if ham else "You")

    def _mode_changed(self) -> None:
        if not self._loading:
            self.required_snr.setValue(self.radio_mode.currentData())
            self._input_changed()

    def _swap(self) -> None:
        start, end = self.start, self.end
        old = (start.location(), start.entry)
        self._loading = True
        try:
            start.set_location(end.location(), end.entry)
            end.set_location(*old)
        finally:
            self._loading = False
        self._input_changed()

    def set_listener(self, listener: Listener) -> None:
        """Change between ham and SWL. Each keeps its own inputs."""
        if listener is not self.listener:
            self._change_listener(listener)
            self._input_changed()

    def _change_listener(self, listener: Listener) -> None:
        leaving, state = self._current_state(), self._other_state
        if not state:
            state = self._first_state(listener)
        self.listener = listener
        self._apply_state(state)
        self._other_state = leaving

    def _first_state(self, listener: Listener) -> dict:
        """Usual values, with your own location moved to your end of the path."""
        state = self._current_state()
        if listener is Listener.SWL:
            state |= {
                "start": None, "end": state["start"], "mode": "AM broadcast",
                "required_snr": 67, "power": 100_000.0, "bands": "BROADCAST",
                "transmit_antenna": _antenna_state(Antenna(AntennaKind.BROADCAST)),
                "receive_antenna": _antenna_state(Antenna(AntennaKind.WHIP)),
            }  # fmt: skip
        else:
            state |= {
                "start": state["end"], "end": None, "mode": "CW",
                "required_snr": 24, "power": 100.0, "bands": "HAM",
                "transmit_antenna": _antenna_state(Antenna(AntennaKind.DIPOLE)),
                "receive_antenna": _antenna_state(Antenna(AntennaKind.DIPOLE)),
            }  # fmt: skip
        return state

    # Keeping

    def path_state(self) -> dict:
        """The path and its station, without the month and sunspots."""
        state = self._current_state()
        del state["scale"]
        return state | {"listener": self.listener.name}

    def open_path(self, state: dict) -> None:
        """Take over a path that `path_state` gave."""
        ham = state.get("listener") != Listener.SWL.name
        listener = Listener.HAM if ham else Listener.SWL
        scale = self.scale.currentText()  # shared by all paths, so it stays
        if listener is not self.listener:
            self._change_listener(listener)
        self._apply_state(state | {"scale": scale})
        self._input_changed()

    def state(self) -> dict:
        return {
            "listener": self.listener.name,
            "current": self._current_state(),
            "other": self._other_state,
        }

    def restore(self, state: dict) -> None:
        """Take over saved inputs. Anything unusable keeps its usual value."""
        if state.get("listener") == Listener.SWL.name:
            self.listener = Listener.SWL
        if isinstance(state.get("other"), dict):
            self._other_state = state["other"]
        if isinstance(state.get("current"), dict):
            self._apply_state(state["current"])
        self._input_changed()

    def _current_state(self) -> dict:
        # Not the month: a new session starts at today's.
        return {
            "start": _location_state(self.start),
            "end": _location_state(self.end),
            "long_path": self.path.currentData(),
            "mode": self.radio_mode.currentText(),
            "required_snr": self.required_snr.value(),
            "power": self.power.value(),
            "bands": self.bands.currentData().name,
            "typed_bands": self.typed_bands.text(),
            "transmit_antenna": _antenna_state(self.transmit_antenna.antenna()),
            "receive_antenna": _antenna_state(self.receive_antenna.antenna()),
            "scale": self.scale.currentText(),
            "noise": self.noise.value(),
            "minimum_angle": self.minimum_angle.value(),
            "reliability": self.reliability.value(),
            "ground": self.ground.currentData().name,
        }

    def _apply_state(self, state: dict) -> None:
        def select(box: QComboBox, index: int) -> None:
            if index < 0:
                raise ValueError("no longer a choice")
            box.setCurrentIndex(index)

        steps = {
            "start": lambda v: _restore_location(self.start, v),
            "end": lambda v: _restore_location(self.end, v),
            "long_path": lambda v: select(self.path, self.path.findData(bool(v))),
            "mode": lambda v: select(self.radio_mode, self.radio_mode.findText(v)),
            "required_snr": lambda v: self.required_snr.setValue(round(v)),
            "power": self.power.setValue,
            "bands": lambda v: select(self.bands, self.bands.findData(Frequencies[v])),
            "typed_bands": self.typed_bands.setText,
            "transmit_antenna": lambda v: _restore_antenna(self.transmit_antenna, v),
            "receive_antenna": lambda v: _restore_antenna(self.receive_antenna, v),
            "scale": lambda v: select(self.scale, self.scale.findText(v)),
            "noise": self.noise.setValue,
            "minimum_angle": self.minimum_angle.setValue,
            "reliability": self.reliability.setValue,
            "ground": lambda v: select(self.ground, self.ground.findData(Ground[v])),
        }
        self._loading = True
        try:
            for name, step in steps.items():
                if name in state:
                    try:
                        if isinstance(state[name], (int, float)) and abs(state[name]) > 1e8:
                            continue  # more than any input box can hold
                        step(state[name])
                    except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
                        continue  # from a damaged file or another version
        finally:
            self._loading = False


def _bands(choice: Frequencies, typed: str) -> tuple[Band, ...]:
    match choice:
        case Frequencies.HAM:
            return HAM_BANDS
        case Frequencies.BROADCAST:
            return BROADCAST_BANDS
        case _:
            return parse_frequencies(typed)


def request_from_state(state: dict, month: int, year: int, sunspots: int) -> CircuitRequest:
    """What the panel would ask for with this `path_state`.

    Raises ValueError, TypeError, KeyError or AttributeError for a damaged one.
    """
    return CircuitRequest(
        transmitter=location_from_state(state["start"]),
        receiver=location_from_state(state["end"]),
        month=month,
        year=year,
        sunspots=sunspots,
        bands=_bands(Frequencies[state["bands"]], state["typed_bands"]),
        transmit_antenna=_antenna_from_state(state["transmit_antenna"]),
        receive_antenna=_antenna_from_state(state["receive_antenna"]),
        power_kw=state["power"] / 1000,
        required_snr=state["required_snr"],
        noise=state["noise"],
        minimum_angle=state["minimum_angle"],
        required_reliability=state["reliability"],
        long_path=bool(state["long_path"]),
        ground=Ground[state["ground"]],
    )


def location_to_state(location: Location) -> dict:
    return {"name": location.name, "lat": location.latitude, "lon": location.longitude}


def location_from_state(state: dict) -> Location:
    return Location(float(state["lat"]), float(state["lon"]), str(state["name"]))


def _location_state(end: LocationInput) -> dict | None:
    location = end.location()
    return location and location_to_state(location) | {"entry": end.entry.name}


def _restore_location(end: LocationInput, state: dict | None) -> None:
    if state is None:
        end.set_location(None)
    else:
        end.set_location(location_from_state(state), Entry[state["entry"]])


def _antenna_state(antenna: Antenna) -> dict:
    return vars(antenna) | {"kind": antenna.kind.name}


def _antenna_from_state(state: dict) -> Antenna:
    return Antenna(**state | {"kind": AntennaKind[state["kind"]]})


def _restore_antenna(box: AntennaInput, state: dict) -> None:
    box.set_antenna(_antenna_from_state(state))
