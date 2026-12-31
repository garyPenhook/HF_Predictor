"""The coverage map tab: choices, animation and export."""

import enum
import math
import threading
from collections.abc import Callable
from dataclasses import replace

from PIL import Image
from PySide6.QtCore import QSignalBlocker, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QImage
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from hfpredictor.model.circuit import Band
from hfpredictor.model.coverage import CoverageMap, Direction, MapRequest
from hfpredictor.service.batch import LatestBatch
from hfpredictor.service.predictor import Answer
from hfpredictor.ui.choice_button import ChoiceButton
from hfpredictor.ui.inputs import InputPanel, Listener
from hfpredictor.ui.save_dialog import ask_save_name
from hfpredictor.ui.theme import theme_for
from hfpredictor.ui.world_map import MapMetric, Projection, WorldMap

TYPING_PAUSE_MS = 300
SPEEDS = {"Slow": 1200, "Normal": 600, "Fast": 250}
EXPORT_SIZE = QSize(1080, 604)
EXPORT_SIZE_ROUND = QSize(720, 764)

MapWork = Callable[[MapRequest, threading.Event], CoverageMap]


class Steps(enum.Enum):
    HOURS = "Hours of the day"
    BANDS = "Bands"


class CoverageTab(QWidget):
    changed = Signal()  # a choice worth keeping
    _answered = Signal(object)
    _exported = Signal(str)

    def __init__(self, inputs: InputPanel, work: MapWork, workers: int):
        super().__init__()
        self._inputs = inputs
        self._frames: list[MapRequest] = []
        self._maps: dict[MapRequest, CoverageMap] = {}
        self._now = 0
        self._last_hour = 0
        self._follow_now = True  # until the user picks an hour
        self._export: threading.Thread | None = None
        # Hams and listeners start from opposite questions; each keeps its own.
        self._directions = {Listener.HAM: Direction.HEARD, Listener.SWL: Direction.HEAR}
        self._frequency = 14.1  # chosen last; the nearest one offered is used
        self._arrange()

        self._service = LatestBatch(work, self._answered.emit, workers)
        self._pause = QTimer(self, singleShot=True, interval=TYPING_PAUSE_MS)
        self._player = QTimer(self, interval=SPEEDS["Normal"])
        self._pause.timeout.connect(self.calculate)
        self._player.timeout.connect(self._advance)
        self._answered.connect(self._show_answer)
        self._exported.connect(self._export_done)
        inputs.changed.connect(self.inputs_changed)
        self._fill_bands()

    def _arrange(self) -> None:
        self.map = WorldMap()
        self.map.clicked.connect(lambda place: self._inputs.set_other_end(self.direction, place))
        self.direction_buttons = self._choices(Direction, self._direction_chosen)
        self.metric_buttons = self._choices(MapMetric, self._metric_chosen)
        self.projection = QComboBox()
        for projection in Projection:
            self.projection.addItem(projection.value, projection)
        self.projection.currentIndexChanged.connect(self._projection_chosen)
        self.projection.setAccessibleName("Kind of map")
        self.band = QComboBox()
        self.band.setAccessibleName("Band")
        self.band.currentIndexChanged.connect(self._band_chosen)
        self.steps = QComboBox()
        for step in Steps:
            self.steps.addItem(step.value, step)
        self.steps.currentIndexChanged.connect(self._steps_chosen)

        self.play = QPushButton("Play")
        self.play.clicked.connect(self._toggle_play)
        self.back, self.forward = QPushButton("◀"), QPushButton("▶")
        for button, step, name in (
            (self.back, -1, "One step back"),
            (self.forward, 1, "One step on"),
        ):
            button.setAccessibleName(name)
            button.setToolTip(name)
            button.setMaximumWidth(40)
            button.clicked.connect(lambda _=False, by=step: self._step(by))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setPageStep(1)
        self.slider.setAccessibleName("Hour or band shown")
        self.slider.valueChanged.connect(self._slider_moved)
        self.position = QLabel()
        self.position.setMinimumWidth(70)
        self.speed = QComboBox()
        self.speed.addItems(list(SPEEDS))
        self.speed.setCurrentText("Normal")
        self.speed.currentTextChanged.connect(lambda text: self._player.setInterval(SPEEDS[text]))

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(180)
        self.progress.setFormat("%v of %m maps")
        self.stop = QPushButton("Cancel")
        self.stop.clicked.connect(self._stop_or_start)
        self.save_picture = QPushButton("Save picture…")
        self.save_picture.clicked.connect(self._save_picture)
        self.save_animation = QPushButton("Save animation…")
        self.save_animation.clicked.connect(self._save_animation)

        first = QHBoxLayout()
        for button in self.direction_buttons.values():
            first.addWidget(button)
        first.addSpacing(10)
        first.addWidget(self.band)
        first.addStretch(1)
        first.addWidget(self.projection)
        second = QHBoxLayout()
        for button in self.metric_buttons.values():
            second.addWidget(button)
        second.addStretch(1)
        second.addWidget(self.save_picture)
        second.addWidget(self.save_animation)
        playing = QGridLayout()
        for column, widget in enumerate(
            (self.play, self.back, self.slider, self.forward, self.position, QLabel("Step through"),
             self.steps, self.speed)
        ):  # fmt: skip
            playing.addWidget(widget, 0, column)
        playing.setColumnStretch(2, 1)
        bottom = QHBoxLayout()
        bottom.addWidget(self.status, 1)
        bottom.addWidget(self.progress)
        bottom.addWidget(self.stop)

        layout = QVBoxLayout(self)
        layout.addLayout(first)
        layout.addLayout(second)
        layout.addWidget(self.map, 1)
        layout.addLayout(playing)
        layout.addLayout(bottom)
        self._set_working(False)

    def _choices(self, kind: type[enum.Enum], chosen: Callable) -> dict:
        group = QButtonGroup(self)
        buttons = {}
        for choice in kind:
            buttons[choice] = ChoiceButton(choice.value)
            group.addButton(buttons[choice])
            buttons[choice].clicked.connect(lambda _=False, value=choice: chosen(value))
        next(iter(buttons.values())).setChecked(True)
        return buttons

    # Choices

    @property
    def direction(self) -> Direction:
        return next(key for key, button in self.direction_buttons.items() if button.isChecked())

    @property
    def current(self) -> MapRequest | None:
        index = self.slider.value()
        return self._frames[index] if index < len(self._frames) else None

    def _direction_chosen(self, direction: Direction) -> None:
        self._directions[self._inputs.listener] = direction
        self.choices_changed()

    def _metric_chosen(self, metric: MapMetric) -> None:
        self.map.set_metric(metric)
        self.changed.emit()

    def _projection_chosen(self) -> None:
        self.map.set_projection(self.projection.currentData())
        self.changed.emit()

    def _band_chosen(self) -> None:
        self._frequency = self.band.currentData().frequency
        if self._frames and self.steps.currentData() is Steps.BANDS:
            self.changed.emit()
            self.slider.setValue(self.band.currentIndex())
        else:
            self.choices_changed()

    def _steps_chosen(self) -> None:
        self._player.stop()
        self.play.setText("Play")
        self.choices_changed()

    def choices_changed(self) -> None:
        self.changed.emit()
        self.inputs_changed()

    def _fill_bands(self) -> None:
        """Offer the bands chosen on the left, keeping the present one if possible."""
        try:
            bands = self._inputs.chosen_bands()
        except ValueError:
            return
        if [self.band.itemData(i) for i in range(self.band.count())] == list(bands):
            return
        with QSignalBlocker(self.band):
            self.band.clear()
            for band in bands:
                self.band.addItem(f"{band.name} ({band.frequency:g} MHz)", band)
            self.band.setCurrentIndex(
                min(range(len(bands)), key=lambda i: abs(bands[i].frequency - self._frequency))
            )

    # Calculating

    def inputs_changed(self) -> None:
        """Something changed that may need other maps."""
        self.direction_buttons[self._directions[self._inputs.listener]].setChecked(True)
        self._fill_bands()
        self.map.set_other_end(self._inputs.other_end(self.direction))
        ham = self._inputs.listener is Listener.HAM
        self.direction_buttons[Direction.HEARD].setText(
            Direction.HEARD.value if ham else "Where is it heard?"
        )
        try:
            frames = self._wanted()
        except ValueError:
            frames = []
        if frames and frames == self._frames:
            self._refresh()
            return
        self._service.cancel()
        self._frames = []
        self._refresh()
        self._set_working(False)
        self.status.setText("Out of date" if self.map.result else "")
        if self.isVisible():
            self._pause.start(TYPING_PAUSE_MS)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if not self._frames:
            self._pause.start(0)

    def _wanted(self) -> list[MapRequest]:
        self._inputs.chosen_bands()  # raises if they are not usable
        band: Band = self.band.currentData()
        hour = self._now if self._follow_now else self._last_hour
        base = self._inputs.map_request(self.direction, band, hour)
        if self.steps.currentData() is Steps.HOURS:
            return [replace(base, hour=number) for number in range(24)]
        return [
            replace(base, band=self.band.itemData(number)) for number in range(self.band.count())
        ]

    def calculate(self) -> None:
        self._pause.stop()
        try:
            frames = self._wanted()
        except ValueError as problem:
            old = " The map is out of date." if self.map.result else ""
            self.status.setText(f"{problem}.{old}")
            return
        by_hour = self.steps.currentData() is Steps.HOURS
        now = self._now if self._follow_now else self._last_hour
        index = now if by_hour else self.band.currentIndex()
        self._frames = frames
        with QSignalBlocker(self.slider):
            self.slider.setRange(0, len(frames) - 1)
            self.slider.setValue(index)
        wanted = set(frames)
        self._maps = {key: value for key, value in self._maps.items() if key in wanted}
        # The one on screen first, then the ones Play will need next.
        order = frames[index:] + frames[:index]
        missing = [frame for frame in order if frame not in self._maps]
        self._service.submit(missing)
        self._set_working(bool(missing))
        self.status.setText("Calculating…" if missing else "")
        self._refresh()

    def _show_answer(self, answer: Answer[CoverageMap]) -> None:
        if answer.number != self._service.number:
            return  # replaced while it was on its way here
        if answer.error is not None:
            self._service.cancel()
            self._set_working(False)
            first_line = str(answer.error).splitlines()[0] if str(answer.error) else "unknown"
            self.status.setText(f"No map. {first_line}")
            self._offer("Try again")
            return
        self._maps[answer.result.request] = answer.result
        if self._complete():
            self._set_working(False)
            self.status.setText("")
        self.progress.setValue(len(self._maps))
        self._refresh()

    def _set_working(self, working: bool) -> None:
        self.progress.setVisible(working)
        self.stop.setVisible(working)
        self.stop.setText("Cancel")
        self.progress.setMaximum(max(1, len(self._frames)))
        self.progress.setValue(len(self._maps))
        self._set_export()

    def _complete(self) -> bool:
        return bool(self._frames) and all(frame in self._maps for frame in self._frames)

    def _offer(self, text: str) -> None:
        """Let the same button start the missing maps again."""
        self.stop.setText(text)
        self.stop.show()

    def _set_export(self) -> None:
        free = self._export is None
        self.save_animation.setEnabled(free and self._complete())
        self.save_picture.setEnabled(free and self.current in self._maps)

    def _stop_or_start(self) -> None:
        if self.stop.text() != "Cancel":
            self.calculate()
            return
        self._service.cancel()
        self._set_working(False)
        self.status.setText("Cancelled")
        self._offer("Continue")

    def _refresh(self) -> None:
        """Show the current map if it is ready; otherwise the last one, greyed."""
        frame = self.current
        ready = self._maps.get(frame) if frame else None
        self.map.show_map(ready or self.map.result, stale=ready is None)
        if frame is not None:
            by_hour = self.steps.currentData() is Steps.HOURS
            self.position.setText(f"{frame.hour:02d} UTC" if by_hour else frame.band.name)
        self._set_export()

    # Moving through the hours or bands

    def _slider_moved(self) -> None:
        frame = self.current
        if frame is not None:
            if self.steps.currentData() is Steps.HOURS:
                self._last_hour = frame.hour
                self._follow_now = frame.hour == self._now
            else:
                with QSignalBlocker(self.band):
                    self.band.setCurrentIndex(self.slider.value())
                self._frequency = frame.band.frequency
        self._refresh()

    def _step(self, by: int) -> None:
        if self._frames:
            self.slider.setValue((self.slider.value() + by) % len(self._frames))

    def _toggle_play(self) -> None:
        if self._player.isActive():
            self._player.stop()
            self.play.setText("Play")
        else:
            self._player.start()
            self.play.setText("Pause")

    def _advance(self) -> None:
        """Wait at the first map that is not ready."""
        if self._frames:
            following = (self.slider.value() + 1) % len(self._frames)
            if self._frames[following] in self._maps:
                self.slider.setValue(following)

    def set_now(self, hour: int) -> None:
        """Follow the clock, unless the user has picked an hour."""
        if hour == self._now:
            return
        self._now = hour
        if self._follow_now and self._frames:
            if self.steps.currentData() is Steps.HOURS:
                with QSignalBlocker(self.slider):
                    self.slider.setValue(hour)
                self._refresh()
            else:
                self.inputs_changed()

    # Export

    def _export_size(self) -> QSize:
        return EXPORT_SIZE_ROUND if self.map.projection is Projection.ROUND else EXPORT_SIZE

    def _save_picture(self) -> None:
        result = self._maps.get(self.current)
        if result is None:
            return
        image = self.map.picture(self._export_size(), theme_for(self.palette()), result)
        name = self._ask_name("png", "Picture (*.png)")
        if name and not image.save(name, "PNG"):
            self.status.setText("The picture could not be saved")

    def _save_animation(self) -> None:
        # Drawn before the question, so later changes cannot get into the file.
        theme, size = theme_for(self.palette()), self._export_size()
        maps = [self._maps.get(frame) for frame in self._frames]
        if not maps or None in maps:
            return
        pictures = [self.map.picture(size, theme, result) for result in maps]
        name = self._ask_name("gif", "Animation (*.gif)")
        if not name:
            return
        pause = self._player.interval()
        # Not a daemon: closing the program waits for a whole file.
        self._export = threading.Thread(target=self._write_gif, args=(name, pictures, pause))
        self._set_export()
        self.status.setText("Saving the animation…")
        self._export.start()

    def _ask_name(self, ending: str, kinds: str) -> str:
        return ask_save_name(self, "Save map", f"coverage.{ending}", kinds)

    def _write_gif(self, name: str, pictures: list[QImage], pause: int) -> None:
        try:
            frames = [_to_pillow(picture) for picture in pictures]
            frames[0].save(name, save_all=True, append_images=frames[1:], duration=pause, loop=0)
            outcome = f"Saved {name}"
        except Exception as error:  # shown to the user
            outcome = f"The animation could not be saved: {error}"
        try:
            self._exported.emit(outcome)
        except RuntimeError:
            pass  # the window has gone

    def _export_done(self, outcome: str) -> None:
        self._export = None
        self._set_export()
        self.status.setText(outcome)

    # Keeping

    def state(self) -> dict:
        return {
            "directions": {who.name: way.name for who, way in self._directions.items()},
            "metric": self.map.quantity.name,
            "projection": self.map.projection.name,
            "frequency": self._frequency,
        }

    def restore(self, state: object) -> None:
        """Take over saved choices. Anything unusable keeps its usual value."""
        state = state if isinstance(state, dict) else {}
        saved = state.get("directions")
        for who in Listener:
            name = saved.get(who.name) if isinstance(saved, dict) else None
            if isinstance(name, str) and name in Direction.__members__:
                self._directions[who] = Direction[name]
        name = state.get("metric")
        if isinstance(name, str) and name in MapMetric.__members__:
            self.metric_buttons[MapMetric[name]].setChecked(True)
            self.map.set_metric(MapMetric[name])
        name = state.get("projection")
        if isinstance(name, str) and name in Projection.__members__:
            self.projection.setCurrentIndex(self.projection.findData(Projection[name]))
        frequency = state.get("frequency")
        if isinstance(frequency, (int, float)) and math.isfinite(frequency):
            self._frequency = float(frequency)
            with QSignalBlocker(self.band):
                self.band.clear()
        self.inputs_changed()

    def close_service(self) -> None:
        self._pause.stop()
        self._player.stop()
        self._service.close()


def _to_pillow(picture: QImage) -> Image.Image:
    size = (picture.width(), picture.height())
    data = bytes(picture.constBits())
    image = Image.frombytes("RGB", size, data, "raw", "RGB", picture.bytesPerLine())
    return image.quantize(64, dither=Image.Dither.NONE)
