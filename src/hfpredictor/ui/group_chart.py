"""Many paths at one hour: paths down, bands across."""

from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFont, QPainter, QPen
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from hfpredictor.model.circuit import Band, CircuitResult
from hfpredictor.ui.charts import Metric, too_weak
from hfpredictor.ui.theme import theme_for


@dataclass(frozen=True)
class Row:
    name: str
    bands: tuple[Band, ...] = ()
    result: CircuitResult | None = None
    problem: str = ""  # why there is no result


class GroupChart(QWidget):
    """Coloured as the Circuit chart, each path by its own limits."""

    selected = Signal()
    opened = Signal()  # double click, or Enter

    NAMES, TOP, GAP, ROW, COLUMN = 220, 24, 2, 26, 46

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[Row] = []
        self.columns: list[Band] = []
        self.hour = 0
        self.shown = Metric.SNR
        self.selection = 0
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("Chart of paths by band. Use the arrow keys to choose a path.")

    def minimumSizeHint(self) -> QSize:
        return QSize(
            self.NAMES + len(self.columns) * self.COLUMN, self.TOP + len(self.rows) * self.ROW
        )

    def set_rows(self, rows: list[Row]) -> None:
        self.rows = rows
        found = {band for row in rows for band in row.bands}
        self.columns = sorted(found, key=lambda band: (band.frequency, band.name))
        self.selection = max(0, min(self.selection, len(rows) - 1))
        self.updateGeometry()
        self.update()

    def set_hour(self, hour: int) -> None:
        self.hour = hour
        self.update()

    def set_metric(self, metric: Metric) -> None:
        self.shown = metric
        self.update()

    def select(self, row: int) -> None:
        if 0 <= row < len(self.rows):
            self.selection = row
            self.update()
            self.selected.emit()

    def row_height(self) -> float:
        """Tall enough to fill the space, but never far apart."""
        space = (self.height() - self.TOP) / max(1, len(self.rows))
        return max(self.ROW, min(40, space))

    def cell_rect(self, row: int, column: int) -> QRectF:
        height = self.row_height()
        width = (self.width() - self.NAMES) / max(1, len(self.columns))
        return QRectF(
            self.NAMES + column * width,
            self.TOP + row * height,
            width - self.GAP,
            height - self.GAP,
        )

    def row_at(self, point: QPointF) -> int | None:
        row = int((point.y() - self.TOP) // self.row_height())
        return row if 0 <= row < len(self.rows) else None

    def text_at(self, point: QPointF) -> str:
        """What to say about the place under the pointer."""
        number = self.row_at(point)
        if number is None:
            return ""
        row = self.rows[number]
        if row.result is None:
            return "\n".join(filter(None, (row.name, row.problem)))
        for column, band in enumerate(self.columns):
            if band in row.bands and self.cell_rect(number, column).contains(point):
                cell = row.result.cells[self.hour][row.bands.index(band)]
                level = cell.usability(row.result.request.required_reliability)
                return (
                    f"{row.name}\n{band.name} ({band.frequency:g} MHz), {self.hour:02d} UTC: "
                    f"{level.value}\n"
                    f"{self.shown.value} {too_weak(self.shown.text(cell))} {self.shown.unit}"
                )
        return row.name

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        theme = theme_for(self.palette())
        painter.fillRect(self.rect(), theme.surface)
        small = QFont(self.font())
        small.setPointSizeF(max(7.0, small.pointSizeF() * 0.85))
        painter.setFont(small)
        painter.setPen(theme.soft_ink)
        for column, band in enumerate(self.columns):
            head = self.cell_rect(0, column)
            painter.drawText(
                QRectF(head.left(), 2, head.width(), self.TOP - 4),
                Qt.AlignmentFlag.AlignCenter,
                band.name,
            )
        for number, row in enumerate(self.rows):
            first = self.cell_rect(number, 0)
            painter.setPen(theme.ink)
            painter.drawText(
                QRectF(8, first.top(), self.NAMES - 16, first.height()),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                painter.fontMetrics().elidedText(
                    row.name, Qt.TextElideMode.ElideMiddle, self.NAMES - 16
                ),
            )
            if row.result is None:
                width = self.width() - self.NAMES - 8
                painter.setPen(theme.soft_ink)
                painter.drawText(
                    QRectF(self.NAMES, first.top(), width, first.height()),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    painter.fontMetrics().elidedText(
                        row.problem or "…", Qt.TextElideMode.ElideRight, width
                    ),
                )
                continue
            cells = row.result.cells[self.hour]
            for column, band in enumerate(self.columns):
                if band not in row.bands:
                    continue
                cell = cells[row.bands.index(band)]
                level = cell.usability(row.result.request.required_reliability)
                rect = self.cell_rect(number, column)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(theme.fill[level])
                painter.drawRoundedRect(rect, 3, 3)
                painter.setPen(theme.text[level])
                painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.shown.text(cell))
        if self.rows:
            first = self.cell_rect(self.selection, 0)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(theme.marker, 3 if self.hasFocus() else 2))
            painter.drawRoundedRect(QRectF(2, first.top(), self.width() - 4, first.height()), 3, 3)

    def mousePressEvent(self, event) -> None:
        row = self.row_at(event.position())
        if row is not None:
            self.select(row)

    def mouseDoubleClickEvent(self, event) -> None:
        row = self.row_at(event.position())
        if row is not None:
            self.select(row)
            self.opened.emit()

    def mouseMoveEvent(self, event) -> None:
        text = self.text_at(event.position())
        if text:
            QToolTip.showText(event.globalPosition().toPoint(), text, self)
        else:
            QToolTip.hideText()

    def keyPressEvent(self, event) -> None:
        match event.key():
            case Qt.Key.Key_Up:
                self.select(self.selection - 1)
            case Qt.Key.Key_Down:
                self.select(self.selection + 1)
            case Qt.Key.Key_Return | Qt.Key.Key_Enter if self.rows:
                self.opened.emit()
            case _:
                super().keyPressEvent(event)
