"""The group chart tab: up to 18 paths at one hour, in saved groups."""

import copy
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSlider,
    QVBoxLayout,
    QWidget,
)

from hfpredictor.engine.runner import EngineCancelled
from hfpredictor.model.circuit import CircuitRequest, CircuitResult, Usability
from hfpredictor.model.location import format_coordinates
from hfpredictor.service.batch import LatestBatch
from hfpredictor.service.predictor import Answer
from hfpredictor.ui.charts import Metric, Swatch
from hfpredictor.ui.choice_button import ChoiceButton
from hfpredictor.ui.group_chart import GroupChart, Row
from hfpredictor.ui.inputs import InputPanel, request_from_state

MAX_PATHS = 18
TYPING_PAUSE_MS = 300
EMPTY = 'Set up a path on the left, then press "Add path".'

CircuitWork = Callable[[CircuitRequest, threading.Event], CircuitResult]


@dataclass
class GroupPath:
    name: str
    inputs: dict  # as InputPanel.path_state gives them


@dataclass
class Group:
    name: str
    paths: list[GroupPath] = field(default_factory=list)


class GroupTab(QWidget):
    changed = Signal()  # something worth keeping
    opened = Signal(dict)  # the inputs of a path to show in the Circuit tab
    _answered = Signal(object)

    def __init__(self, inputs: InputPanel, work: CircuitWork, workers: int):
        super().__init__()
        self._inputs = inputs
        self.groups = [Group("My group")]
        self._wanted: list[CircuitRequest | str] = []  # by path; text says why not
        self._results: dict[CircuitRequest, CircuitResult | str] = {}
        self._now: datetime | None = None  # the start of the present hour
        self._arrange()

        def one(request: CircuitRequest, cancel: threading.Event) -> tuple:
            """One failed path must not stop the others."""
            try:
                return request, work(request, cancel)
            except EngineCancelled:
                raise
            except Exception as error:  # shown in the path's row
                return request, (str(error).splitlines() or ["Unknown error"])[0]

        self._service = LatestBatch(one, self._answered.emit, workers)
        self._pause = QTimer(self, singleShot=True, interval=TYPING_PAUSE_MS)
        self._pause.timeout.connect(self.calculate)
        self._answered.connect(self._show_answer)
        inputs.changed.connect(self.refresh)
        self._fill_groups(0)

    def _arrange(self) -> None:
        self.group_box = QComboBox()
        self.group_box.setAccessibleName("Group")
        self.group_box.setMinimumWidth(180)
        self.group_box.currentIndexChanged.connect(self._group_chosen)
        self.group_button = QPushButton("Group")
        menu = QMenu(self.group_button)
        menu.addAction("New group…", self._new_group)
        menu.addAction("Rename group…", self._rename_group)
        menu.addAction("Copy group…", self._copy_group)
        self.delete_action = menu.addAction("Delete group", self._delete_group)
        self.group_button.setMenu(menu)

        self.add_button = QPushButton("Add path")
        self.add_button.clicked.connect(self.add_path)
        self.path_button = QPushButton("Path")
        menu = QMenu(self.path_button)
        menu.addAction("Open in the Circuit tab", self.open_path)
        menu.addAction("Rename path…", self._rename_path)
        menu.addAction("Replace with the path on the left", self.replace_path)
        menu.addAction("Move up", lambda: self.move_path(-1))
        menu.addAction("Move down", lambda: self.move_path(1))
        menu.addAction("Remove path", self.remove_path)
        self.path_button.setMenu(menu)

        self.metric_buttons = {}
        choices = QButtonGroup(self)
        metrics = QHBoxLayout()
        for metric in Metric:
            button = ChoiceButton(metric.value)
            button.clicked.connect(lambda _=False, chosen=metric: self._set_metric(chosen))
            choices.addButton(button)
            metrics.addWidget(button)
            self.metric_buttons[metric] = button
        self.metric_buttons[Metric.SNR].setChecked(True)
        self.unit = QLabel()
        self.unit.setWordWrap(True)
        metrics.addSpacing(8)
        metrics.addWidget(self.unit, 1)

        self.chart = GroupChart()
        self.chart.opened.connect(self.open_path)
        scroll = QScrollArea()
        scroll.setWidget(self.chart)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        # The arrow keys belong to the chart, which then scrolls into view.
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        # Later, because a new row has no room yet.
        self._scroll_soon = QTimer(self, singleShot=True, interval=0)
        self._scroll_soon.timeout.connect(self._scroll_to_path)
        self.chart.selected.connect(self._scroll_soon.start)
        self._scroll = scroll

        self.now_button = QPushButton("Now")
        self.now_button.setToolTip("Follow the clock again")
        self.now_button.clicked.connect(lambda: self.ahead.setValue(0))
        self.ahead = QSlider(Qt.Orientation.Horizontal)
        self.ahead.setRange(0, 23)
        self.ahead.setPageStep(1)
        self.ahead.setTickPosition(QSlider.TickPosition.TicksBelow)
        self.ahead.setAccessibleName("Hours ahead")
        self.ahead.valueChanged.connect(self._show_hour)
        self.position = QLabel()
        self.position.setMinimumWidth(190)
        time = QHBoxLayout()
        time.addWidget(self.now_button)
        time.addWidget(self.ahead, 1)
        time.addWidget(self.position)

        legend = QHBoxLayout()
        for level, text in (
            (Usability.GOOD, "Good: as often as the path needs"),
            (Usability.MARGINAL, "Marginal: 50% of days or more"),
            (Usability.UNLIKELY, "Unlikely"),
        ):
            legend.addWidget(Swatch(level))
            legend.addWidget(QLabel(text))
            legend.addSpacing(10)
        legend.addStretch(1)

        self.status = QLabel()
        self.status.setWordWrap(True)
        self.again = QPushButton("Try again")
        self.again.clicked.connect(self._try_again)
        self.again.hide()

        first = QHBoxLayout()
        first.addWidget(self.group_box)
        first.addWidget(self.group_button)
        first.addStretch(1)
        first.addWidget(self.add_button)
        first.addWidget(self.path_button)
        bottom = QHBoxLayout()
        bottom.addWidget(self.status, 1)
        bottom.addWidget(self.again)
        layout = QVBoxLayout(self)
        layout.addLayout(first)
        layout.addLayout(metrics)
        layout.addLayout(time)
        layout.addWidget(scroll, 1)
        layout.addLayout(legend)
        layout.addLayout(bottom)
        self._set_metric(Metric.SNR, keep=False)

    # The hour

    @property
    def hour(self) -> int:
        now = self._now.hour if self._now else 0
        return (now + self.ahead.value()) % 24

    def set_now(self, now: datetime) -> None:
        """Follow the clock, or keep the hour chosen until it arrives.

        The computer may have slept, so any number of hours may have passed.
        """
        now = now.replace(minute=0, second=0, microsecond=0)
        passed = (now - self._now) // timedelta(hours=1) if self._now else 0
        self._now = now
        with QSignalBlocker(self.ahead):
            self.ahead.setValue(self.ahead.value() - passed)  # never below 0
        self._show_hour()

    def _show_hour(self) -> None:
        ahead = self.ahead.value()
        when = "now" if not ahead else f"{ahead} hour{'s' if ahead > 1 else ''} ahead"
        self.position.setText(f"{self.hour:02d} UTC, {when}")
        self.now_button.setEnabled(ahead > 0)
        self.chart.set_hour(self.hour)

    def _set_metric(self, metric: Metric, keep: bool = True) -> None:
        self.chart.set_metric(metric)
        self.unit.setText(f"Numbers in {metric.unit}")
        if keep:
            self.changed.emit()

    # Predicting

    @property
    def group(self) -> Group:
        return self.groups[max(0, self.group_box.currentIndex())]

    def refresh(self) -> None:
        """The paths, the month or the sunspots may have changed."""
        wanted: list[CircuitRequest | str] = []
        for path in self.group.paths:
            try:
                wanted.append(request_from_state(path.inputs, *self._inputs.month_and_sunspots()))
            except (ValueError, TypeError, KeyError, AttributeError, OverflowError) as error:
                known = isinstance(error, ValueError)
                wanted.append(str(error) if known else "This path cannot be read")
        if wanted != self._wanted:
            self._service.cancel()
            self._wanted = wanted
            self._results = {key: value for key, value in self._results.items() if key in wanted}
            if self.isVisible():
                self._pause.start()
        self._show_rows()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._pause.start(0)
        self._pause.setInterval(TYPING_PAUSE_MS)

    def _missing(self) -> list[CircuitRequest]:
        requests = dict.fromkeys(one for one in self._wanted if not isinstance(one, str))
        return [request for request in requests if request not in self._results]

    def calculate(self) -> None:
        self._pause.stop()
        missing = self._missing()
        if missing:
            self._service.submit(missing)
        self._show_rows()

    def _show_answer(self, answer: Answer[tuple]) -> None:
        if answer.number != self._service.number:
            return  # replaced while it was on its way here
        request, outcome = answer.result
        self._results[request] = outcome
        self._show_rows()

    def _try_again(self) -> None:
        self._results = {
            key: value for key, value in self._results.items() if not isinstance(value, str)
        }
        self.calculate()

    def _show_rows(self) -> None:
        rows = []
        for path, wanted in zip(self.group.paths, self._wanted, strict=True):
            if isinstance(wanted, str):
                rows.append(Row(path.name, problem=wanted))
                continue
            outcome = self._results.get(wanted)
            if isinstance(outcome, str):
                rows.append(Row(path.name, wanted.bands, problem=f"No prediction. {outcome}"))
            else:
                rows.append(Row(path.name, wanted.bands, outcome))
        self.chart.set_rows(rows)
        self.again.setVisible(any(isinstance(value, str) for value in self._results.values()))
        full = len(rows) >= MAX_PATHS
        self.add_button.setEnabled(not full)
        self.add_button.setToolTip(
            f"A group holds at most {MAX_PATHS} paths"
            if full
            else "Add the path on the left, with its antennas, power, mode and bands"
        )
        self.path_button.setEnabled(bool(rows))
        self.delete_action.setEnabled(len(self.groups) > 1)
        if not rows:
            self.status.setText(EMPTY)
        elif self._missing():
            self.status.setText("Calculating…")
        else:
            self.status.setText(
                "Month and sunspots are those on the left. Double-click a path to open it."
            )

    # Paths

    def _panel_path(self) -> GroupPath | None:
        """The path on the left, or None with the reason shown."""
        try:
            request = self._inputs.request()
        except ValueError as problem:
            self.status.setText(f"The path on the left cannot be used: {problem}.")
            return None
        start, end = (
            place.name or format_coordinates(place)
            for place in (request.transmitter, request.receiver)
        )
        long = " (long path)" if request.long_path else ""
        return GroupPath(f"{start} → {end}{long}", self._inputs.path_state())

    def add_path(self) -> None:
        if len(self.group.paths) >= MAX_PATHS:
            return
        path = self._panel_path()
        if path is not None:
            self.group.paths.append(path)
            self._paths_changed(len(self.group.paths) - 1)

    def replace_path(self) -> None:
        path = self._panel_path()
        if path is not None and self.group.paths:
            self.group.paths[self.chart.selection] = path
            self._paths_changed(self.chart.selection)

    def move_path(self, by: int) -> None:
        paths, old = self.group.paths, self.chart.selection
        new = old + by
        if 0 <= new < len(paths):
            paths[old], paths[new] = paths[new], paths[old]
            self._paths_changed(new)

    def remove_path(self) -> None:
        if self.group.paths:
            del self.group.paths[self.chart.selection]
            self._paths_changed(self.chart.selection)

    def open_path(self) -> None:
        if self.group.paths:
            self.opened.emit(copy.deepcopy(self.group.paths[self.chart.selection].inputs))

    def _rename_path(self) -> None:
        path = self.group.paths[self.chart.selection]
        name = self._ask_name("Rename path", path.name)
        if name:
            path.name = name
            self._paths_changed(self.chart.selection)

    def _paths_changed(self, select: int) -> None:
        self.changed.emit()
        self.refresh()
        self.chart.select(max(0, min(select, len(self.group.paths) - 1)))

    def _scroll_to_path(self) -> None:
        if not self.chart.rows:
            return
        rect = self.chart.cell_rect(self.chart.selection, 0)
        self._scroll.ensureVisible(
            self._scroll.horizontalScrollBar().value(), int(rect.center().y()), 0, 30
        )

    # Groups

    def _fill_groups(self, index: int) -> None:
        with QSignalBlocker(self.group_box):
            self.group_box.clear()
            self.group_box.addItems([group.name for group in self.groups])
            self.group_box.setCurrentIndex(index)
        self._group_chosen()

    def _group_chosen(self) -> None:
        self.chart.selection = 0
        self.changed.emit()
        self.refresh()

    def _add_group(self, group: Group) -> None:
        self.groups.append(group)
        self._fill_groups(len(self.groups) - 1)

    def _new_group(self) -> None:
        name = self._ask_name("New group", "")
        if name:
            self._add_group(Group(name))

    def _copy_group(self) -> None:
        name = self._ask_name("Copy group", f"{self.group.name} copy")
        if name:
            self._add_group(Group(name, copy.deepcopy(self.group.paths)))

    def _rename_group(self) -> None:
        name = self._ask_name("Rename group", self.group.name)
        if name:
            self.group.name = name
            self.group_box.setItemText(self.group_box.currentIndex(), name)
            self.changed.emit()

    def _delete_group(self) -> None:
        group = self.group
        count = len(group.paths)
        what = f'Delete "{group.name}" and its {count} path{"" if count == 1 else "s"}?'
        if len(self.groups) < 2 or not self._confirm(what):
            return
        index = self.group_box.currentIndex()
        del self.groups[index]
        self._fill_groups(min(index, len(self.groups) - 1))

    def _ask_name(self, title: str, name: str) -> str:
        text, accepted = QInputDialog.getText(self, title, "Name:", QLineEdit.EchoMode.Normal, name)
        return " ".join(text.split()) if accepted else ""

    def _confirm(self, question: str) -> bool:
        return QMessageBox.question(self, "Group chart", question) == QMessageBox.StandardButton.Yes

    # Keeping

    def state(self) -> dict:
        return {
            "current": self.group_box.currentIndex(),
            "metric": self.chart.shown.name,
            "groups": [
                {
                    "name": group.name,
                    "paths": [{"name": p.name, "inputs": p.inputs} for p in group.paths],
                }
                for group in self.groups
            ],
        }

    def restore(self, state: object) -> None:
        """Take over saved groups. A path that cannot be used is kept, and says so."""
        if not isinstance(state, dict):
            return
        groups = []
        for saved in _dicts(state.get("groups")):
            paths = [
                GroupPath(str(path.get("name", "")), path["inputs"])
                for path in _dicts(saved.get("paths"))
                if isinstance(path.get("inputs"), dict)
            ]
            groups.append(Group(str(saved.get("name", "")), paths[:MAX_PATHS]))
        if groups:
            self.groups = groups
            current = state.get("current")
            usable = isinstance(current, int) and 0 <= current < len(groups)
            self._fill_groups(current if usable else 0)
        name = state.get("metric")
        if isinstance(name, str) and name in Metric.__members__:
            metric = Metric[name]
            self.metric_buttons[metric].setChecked(True)
            self._set_metric(metric, keep=False)

    def close_service(self) -> None:
        self._pause.stop()
        self._scroll_soon.stop()
        self._service.close()


def _dicts(content: object) -> list[dict]:
    return [one for one in content if isinstance(one, dict)] if isinstance(content, list) else []
