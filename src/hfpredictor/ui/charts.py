"""The two circuit charts. Both share the same hour columns."""

import enum
import math
from datetime import timedelta

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

from hfpredictor.data.heard import Heard
from hfpredictor.model.circuit import Cell, CircuitResult, Usability
from hfpredictor.model.muf_now import MufNow
from hfpredictor.ui.theme import Theme, theme_for

LEFT, RIGHT = 62, 10
STALE_OPACITY = 0.35
LONGEST_GAP = timedelta(hours=1.5)  # in the line of live values


class Metric(enum.Enum):
    SNR = "Signal to noise"
    RELIABILITY = "Reliability"
    SIGNAL = "Signal strength"
    ANGLE = "Takeoff angle"

    def text(self, cell: Cell) -> str:
        """The engine's printed value; reliability as a percentage."""
        if cell.snr == -math.inf and self in (Metric.SNR, Metric.SIGNAL):
            return "–"  # too weak for the engine to print
        match self:
            case Metric.SNR:
                return f"{cell.snr:.0f}"
            case Metric.RELIABILITY:
                return f"{cell.reliability * 100:.0f}"
            case Metric.SIGNAL:
                return f"{cell.signal:.0f}"
            case _:
                return f"{cell.angle:.1f}"

    @property
    def unit(self) -> str:
        return {
            Metric.SNR: "dB in 1 Hz",
            Metric.RELIABILITY: "% of days in the month",
            Metric.SIGNAL: "dBW",
            Metric.ANGLE: "degrees",
        }[self]


def too_weak(text: str) -> str:
    """Say in words what the chart shows as a dash."""
    return "below -999" if text == "–" else text


class _HourChart(QWidget):
    """Shared: the result, the current hour, and greying of old results."""

    def __init__(self) -> None:
        super().__init__()
        self.result: CircuitResult | None = None
        self.stale = False
        self.now_hour = 0
        self.setMouseTracking(True)

    def set_stale(self, stale: bool) -> None:
        self.stale = stale
        self.update()

    def set_now(self, hour: int) -> None:
        self.now_hour = hour
        self.update()

    def column_width(self) -> float:
        return (self.width() - LEFT - RIGHT) / 24

    def hour_at(self, x: float) -> int | None:
        hour = int((x - LEFT) // self.column_width())
        return hour if 0 <= hour < 24 else None

    def _begin(self) -> QPainter:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillRect(self.rect(), theme_for(self.palette()).surface)
        if self.stale:
            painter.setOpacity(STALE_OPACITY)
        return painter

    def _small(self) -> QFont:
        font = QFont(self.font())
        font.setPointSizeF(max(7.0, font.pointSizeF() * 0.85))
        return font


class BandChart(_HourChart):
    """Bands down, hours across. Colour is usability, the number is the metric."""

    selected = Signal(int, int)  # hour, band

    TOP, GAP = 40, 2

    def __init__(self) -> None:
        super().__init__()
        self.shown = Metric.SNR
        self.selection = (0, 0)
        self.heard: Heard | None = None
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("Chart of bands by hour. Use the arrow keys to move.")

    def minimumSizeHint(self) -> QSize:
        return QSize(560, 210)

    def set_result(self, result: CircuitResult) -> None:
        self.result = result
        hour, band = self.selection
        self.selection = (hour, min(band, len(result.request.bands) - 1))
        self.stale = False
        self.update()

    def set_heard(self, heard: Heard | None) -> None:
        """Marks for this path. They must belong to the result shown."""
        self.heard = heard
        self.update()

    def heard_text(self, hour: int, band: int) -> str:
        """Nothing if there were no reports, because that means nothing."""
        count = self.heard.counts.get((hour, band), 0) if self.heard else 0
        return f"heard on {count} of {len(self.heard.days)} days" if count else ""

    def set_metric(self, metric: Metric) -> None:
        self.shown = metric
        self.update()

    def select(self, hour: int, band: int) -> None:
        self.selection = (hour, band)
        self.update()
        self.selected.emit(hour, band)

    def cell_rect(self, hour: int, band: int) -> QRectF:
        width = self.column_width()
        height = (self.height() - self.TOP - 4) / len(self.result.request.bands)
        return QRectF(
            LEFT + hour * width, self.TOP + band * height, width - self.GAP, height - self.GAP
        )

    def cell_at(self, point: QPointF) -> tuple[int, int] | None:
        if self.result is None:
            return None
        hour = self.hour_at(point.x())
        bands = len(self.result.request.bands)
        band = int((point.y() - self.TOP) // ((self.height() - self.TOP - 4) / bands))
        return (hour, band) if hour is not None and 0 <= band < bands else None

    def paintEvent(self, event) -> None:
        painter = self._begin()
        theme = theme_for(self.palette())
        if self.result is None:
            return
        request = self.result.request
        small = self._small()
        painter.setFont(small)
        painter.setPen(theme.soft_ink)
        painter.drawText(
            QRectF(4, 19, LEFT - 12, 16),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
            "UTC",
        )
        for hour in range(24):
            x, width = LEFT + hour * self.column_width(), self.column_width() - self.GAP
            is_now = hour == self.now_hour
            painter.setPen(theme.ink if is_now else theme.soft_ink)
            if is_now:
                painter.drawText(
                    QRectF(x - 20, 2, width + 40, 16), Qt.AlignmentFlag.AlignCenter, "now"
                )
            painter.drawText(QRectF(x, 19, width, 16), Qt.AlignmentFlag.AlignCenter, f"{hour:02d}")

        widest = max(
            painter.fontMetrics().horizontalAdvance(self.shown.text(cell))
            for cells in self.result.cells
            for cell in cells
        )
        for band, details in enumerate(request.bands):
            first = self.cell_rect(0, band)
            painter.setPen(theme.ink)
            painter.drawText(
                QRectF(4, first.top(), LEFT - 12, first.height()),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                details.name,
            )
            for hour in range(24):
                cell = self.result.cells[hour][band]
                level = cell.usability(request.required_reliability)
                rect = self.cell_rect(hour, band)
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(theme.fill[level])
                painter.drawRoundedRect(rect, 3, 3)
                if widest <= rect.width():
                    painter.setPen(theme.text[level])
                    painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.shown.text(cell))
                count = self.heard.counts.get((hour, band), 0) if self.heard else 0
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(theme.text[level] if level is Usability.GOOD else theme.ink)
                if count:
                    full = rect.width() - 4
                    long = full * count / len(self.heard.days)
                    painter.drawRect(QRectF(rect.left() + 2, rect.bottom() - 2.5, long, 2.5))

        painter.setBrush(Qt.BrushStyle.NoBrush)
        now = self.cell_rect(self.now_hour, 0).united(
            self.cell_rect(self.now_hour, len(request.bands) - 1)
        )
        painter.setPen(QPen(theme.soft_ink, 1))
        painter.drawRoundedRect(now.adjusted(-1, -1, 1, 1), 3, 3)
        painter.setPen(QPen(theme.marker, 3 if self.hasFocus() else 2))
        painter.drawRoundedRect(self.cell_rect(*self.selection), 3, 3)

    def mousePressEvent(self, event) -> None:
        cell = self.cell_at(event.position())
        if cell is not None:
            self.select(*cell)

    def mouseMoveEvent(self, event) -> None:
        cell = self.cell_at(event.position())
        if cell is None:
            QToolTip.hideText()
            return
        hour, band = cell
        values = self.result.cells[hour][band]
        level = values.usability(self.result.request.required_reliability)
        heard = self.heard_text(hour, band)
        heard = f"\nMorse {heard}" if heard else ""
        QToolTip.showText(
            event.globalPosition().toPoint(),
            f"{self.result.request.bands[band].name}, {hour:02d} UTC: {level.value}\n"
            f"{self.shown.value} {too_weak(self.shown.text(values))} {self.shown.unit}"
            f"{heard}",
            self,
        )

    def keyPressEvent(self, event) -> None:
        steps = {
            Qt.Key.Key_Left: (-1, 0),
            Qt.Key.Key_Right: (1, 0),
            Qt.Key.Key_Up: (0, -1),
            Qt.Key.Key_Down: (0, 1),
        }
        if self.result is None or event.key() not in steps:
            super().keyPressEvent(event)
            return
        hour, band = self.selection
        across, down = steps[event.key()]
        bands = len(self.result.request.bands)
        self.select((hour + across) % 24, max(0, min(bands - 1, band + down)))


class MufChart(_HourChart):
    """The MUF through the day, and the best band as markers on the same scale."""

    TOP, BOTTOM = 8, 8

    def __init__(self) -> None:
        super().__init__()
        self.live: list[MufNow] = []
        self.setMinimumHeight(100)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setAccessibleName("Chart of the maximum usable frequency and the best band by hour")

    def sizeHint(self) -> QSize:
        return QSize(560, 100)

    def set_result(self, result: CircuitResult) -> None:
        self.result = result
        self.stale = False
        self.update()

    def set_live(self, live: list[MufNow]) -> None:
        """Today's values for this path, oldest first."""
        self.live = live
        self.update()

    def _top_frequency(self) -> int:
        highest = max(
            *self.result.muf,
            *(band.frequency for band in self.result.request.bands),
            *(point.frequency for point in self.live),
        )
        return int(highest // 5 + 1) * 5

    def _y(self, frequency: float) -> float:
        height = self.height() - self.TOP - self.BOTTOM
        return self.height() - self.BOTTOM - height * frequency / self._top_frequency()

    def _x(self, hour: float) -> float:
        return LEFT + hour * self.column_width() + (self.column_width() - BandChart.GAP) / 2

    def paintEvent(self, event) -> None:
        painter = self._begin()
        theme = theme_for(self.palette())
        if self.result is None:
            return
        painter.setFont(self._small())
        step = 5 if self._top_frequency() <= 30 else 10
        for frequency in range(0, self._top_frequency() + 1, step):
            y = self._y(frequency)
            painter.setPen(QPen(theme.grid if frequency else theme.axis, 1))
            painter.drawLine(QPointF(LEFT, y), QPointF(self.width() - RIGHT, y))
            painter.setPen(theme.soft_ink)
            label = f"{frequency} MHz" if frequency else "0"
            painter.drawText(
                QRectF(0, y - 8, LEFT - 8, 16),
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight,
                label,
            )
        painter.setPen(QPen(theme.soft_ink, 1))
        now = self._x(self.now_hour)
        painter.drawLine(QPointF(now, self.TOP), QPointF(now, self.height() - self.BOTTOM))

        line = QPainterPath(QPointF(self._x(0), self._y(self.result.muf[0])))
        for hour in range(1, 24):
            line.lineTo(self._x(hour), self._y(self.result.muf[hour]))
        painter.setPen(QPen(theme.line, 2))
        painter.drawPath(line)

        for hour in range(24):
            band = self.result.best_band(hour)
            if band is not None:
                y = self._y(self.result.request.bands[band].frequency)
                painter.setPen(QPen(theme.surface, 2))
                painter.setBrush(theme.marker)
                painter.drawEllipse(QPointF(self._x(hour), y), 5, 5)
        self._draw_live(painter, theme)

    def _draw_live(self, painter: QPainter, theme: Theme) -> None:
        if not self.live:
            return
        path, last, places = QPainterPath(), None, []
        for point in self.live:
            place = QPointF(self._x(_live_hour(point)), self._y(point.frequency))
            places.append(place)
            joined = last is not None and point.time - last.time <= LONGEST_GAP
            # Midnight is at the left edge, so the line starts again there.
            if joined and point.time.date() == last.time.date():
                path.lineTo(place)
            else:
                path.moveTo(place)
            last = point
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(theme.ink, 1.5, Qt.PenStyle.DashLine))
        painter.drawPath(path)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(theme.ink)
        for place in places[:-1]:
            painter.drawEllipse(place, 2.5, 2.5)
        draw_diamond(painter, places[-1], theme)

    def mouseMoveEvent(self, event) -> None:
        hour = self.hour_at(event.position().x()) if self.result else None
        if hour is None:
            QToolTip.hideText()
            return
        band = self.result.best_band(hour)
        best = self.result.request.bands[band].name if band is not None else "none"
        live = ""
        for point in self.live:
            if round(_live_hour(point)) == hour:  # the column it is drawn in
                live = f"MUF {point.frequency:.1f} MHz (live, {point.time:%Y-%m-%d %H:%M} UTC)\n"
        QToolTip.showText(
            event.globalPosition().toPoint(),
            f"{hour:02d} UTC\nMUF {self.result.muf[hour]:.1f} MHz (month)\n{live}Best band: {best}",
            self,
        )


def _live_hour(point: MufNow) -> float:
    """Whole hours are in the middle of their column. The last minutes stay in the last."""
    return min(point.time.hour + point.time.minute / 60, 23.4)


def draw_diamond(painter: QPainter, centre: QPointF, theme: Theme) -> None:
    painter.setPen(QPen(theme.surface, 2))
    painter.setBrush(theme.ink)
    points = [centre + QPointF(x, y) for x, y in ((0, -7), (7, 0), (0, 7), (-7, 0))]
    painter.drawPolygon(points)


class Swatch(QWidget):
    """A small piece of chart colour for a legend."""

    def __init__(self, kind: Usability | str):
        super().__init__()
        self._kind = kind
        self.setFixedSize(18, 14)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        theme = theme_for(self.palette())
        if self._kind == "line":
            painter.setPen(QPen(theme.line, 2))
            painter.drawLine(0, 7, 18, 7)
            return
        if self._kind == "live":
            draw_diamond(painter, QPointF(9, 7), theme)
            return
        painter.setPen(Qt.PenStyle.NoPen)
        if self._kind == "marker":
            painter.setBrush(theme.marker)
            painter.drawEllipse(QPointF(9, 7), 4, 4)
        else:
            painter.setBrush(theme.fill[self._kind])
            painter.drawRoundedRect(QRectF(0, 0, 18, 14), 3, 3)
