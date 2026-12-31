"""Paints one coverage map: values, outlines, day/night line, and legend."""

import bisect
import calendar
import enum
import json
import math
from pathlib import Path

from PySide6.QtCore import QPointF, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen, QTransform
from PySide6.QtWidgets import QSizePolicy, QToolTip, QWidget

import hfpredictor.data
from hfpredictor.model.circuit import LONG_WAY_ROUND_KM
from hfpredictor.model.coverage import (
    DIRECTIONAL,
    GRID,
    CoverageMap,
    Direction,
    MapPoint,
    MapRequest,
    day_night_line,
)
from hfpredictor.model.location import (
    Location,
    distance_km,
    format_coordinates,
    format_grid,
    initial_bearing,
)
from hfpredictor.ui.charts import STALE_OPACITY
from hfpredictor.ui.theme import Theme, theme_for

OUTLINES = Path(hfpredictor.data.__file__).with_name("outlines.json")
SCALE = 6  # image points for each degree step below
FLAT_WIDTH, FLAT_HEIGHT = (GRID - 1) * 2 * SCALE, (GRID - 1) * SCALE
LEGEND_WIDTH = 640
ROUND = 400  # image points across the round map
OUTSIDE = 255
HEADER, LEGEND = 42, 40


class MapMetric(enum.Enum):
    SNR = "Signal to noise"
    RELIABILITY = "Reliability"
    SIGNAL = "Signal strength"
    MUF = "MUF"

    @property
    def unit(self) -> str:
        return {
            MapMetric.SNR: "dB in 1 Hz",
            MapMetric.RELIABILITY: "% of days in the month",
            MapMetric.SIGNAL: "dBW",
            MapMetric.MUF: "MHz",
        }[self]

    def of(self, point: MapPoint) -> float:
        match self:
            case MapMetric.SNR:
                return point.snr
            case MapMetric.RELIABILITY:
                return point.reliability * 100
            case MapMetric.SIGNAL:
                return point.signal
            case _:
                return point.muf

    def edges(self, request: MapRequest) -> list[float]:
        """Where the colour changes. SNR steps start from what the mode needs."""
        match self:
            case MapMetric.SNR:
                return [request.required_snr + step for step in (-20, -10, 0, 10, 20)]
            case MapMetric.RELIABILITY:
                return [10, 30, 50, 70, 90]
            case MapMetric.SIGNAL:
                return [-160, -150, -140, -130, -120]
            case _:
                return [5, 10, 15, 20, 25]


class Projection(enum.Enum):
    FLAT = "World"
    ROUND = "Centred on the station"


def _ramp(theme: Theme) -> list[QColor]:
    """From nothing to strong, in one hue."""
    dark = theme.surface.lightness() < 128
    steps = (
        ("#2b2b2b", "#0e3d7e", "#1757ac", "#257de0", "#6aabf1", "#b6d5f8")
        if dark
        else ("#efefef", "#cce3fd", "#9dc8f7", "#519ced", "#1b64be", "#0e3d7e")
    )
    return [QColor(step) for step in steps]


def field_image(result: CoverageMap, metric: MapMetric) -> bytes:
    """Values between the grid points, one byte each, north at the top.

    Values are smoothed, not colours, so each colour has a clean edge.
    """
    edges = metric.edges(result.request)
    low, high = _byte_range(edges)
    rows = []
    for row in reversed(range(GRID)):
        line = result.points[row * GRID : (row + 1) * GRID]
        rows.append(
            bytes(
                round((min(max(metric.of(point), low), high) - low) / (high - low) * 254)
                for point in line
            )
        )
    small = QImage(b"".join(rows), GRID, GRID, GRID, QImage.Format.Format_Grayscale8)
    large = small.scaled(
        GRID * 2 * SCALE,
        GRID * SCALE,
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    # Each point is the middle of its square, so half a square goes at the edges.
    large = large.copy(SCALE, SCALE // 2, FLAT_WIDTH, FLAT_HEIGHT)
    large = large.convertToFormat(QImage.Format.Format_Grayscale8)
    data, stride = bytes(large.constBits()), large.bytesPerLine()
    return b"".join(data[y * stride : y * stride + FLAT_WIDTH] for y in range(FLAT_HEIGHT))


def _byte_range(edges: list[float]) -> tuple[float, float]:
    margin = edges[1] - edges[0]
    return edges[0] - margin, edges[-1] + margin


def _colour_table(edges: list[float], colours: list[QColor]) -> list[int]:
    low, high = _byte_range(edges)
    table = [
        colours[bisect.bisect_right(edges, low + (high - low) * byte / 254 + 1e-6)].rgba()
        for byte in range(255)
    ]
    return [*table, QColor(0, 0, 0, 0).rgba()]


class _Round:
    """Azimuthal equidistant: straight lines from the centre are true bearings."""

    def __init__(self, centre: Location):
        # Exactly at a pole every longitude is the same place, and none can be found.
        self.latitude = math.radians(max(-89.999, min(89.999, centre.latitude)))
        self.longitude = math.radians(centre.longitude)
        self._sin, self._cos = math.sin(self.latitude), math.cos(self.latitude)

    def place(self, latitude: float, longitude: float) -> tuple[float, float]:
        """Position in a circle of radius 1, y downwards."""
        lat, turn = math.radians(latitude), math.radians(longitude) - self.longitude
        cosine = self._sin * math.sin(lat) + self._cos * math.cos(lat) * math.cos(turn)
        distance = math.acos(max(-1.0, min(1.0, cosine)))
        azimuth = math.atan2(
            math.sin(turn) * math.cos(lat),
            self._cos * math.sin(lat) - self._sin * math.cos(lat) * math.cos(turn),
        )
        radius = distance / math.pi
        return radius * math.sin(azimuth), -radius * math.cos(azimuth)

    def find(self, x: float, y: float) -> tuple[float, float] | None:
        """Latitude and longitude of a position, or None outside the circle."""
        radius = math.hypot(x, y)
        if radius > 1:
            return None
        distance, azimuth = radius * math.pi, math.atan2(x, -y)
        sine = self._sin * math.cos(distance)
        sine += self._cos * math.sin(distance) * math.cos(azimuth)
        lat = math.asin(max(-1.0, min(1.0, sine)))
        lon = self.longitude + math.atan2(
            math.sin(azimuth) * math.sin(distance) * self._cos,
            math.cos(distance) - self._sin * sine,
        )
        return math.degrees(lat), (math.degrees(lon) + 180) % 360 - 180

    def lookup(self) -> list[int]:
        """For each point of the round image, where its value is in the flat one."""
        table = []
        for row in range(ROUND):
            y = (row + 0.5) / ROUND * 2 - 1
            for column in range(ROUND):
                found = self.find((column + 0.5) / ROUND * 2 - 1, y)
                if found is None:
                    table.append(FLAT_WIDTH * FLAT_HEIGHT)
                    continue
                line = min(int((90 - found[0]) / 180 * FLAT_HEIGHT), FLAT_HEIGHT - 1)
                across = min(int((found[1] + 180) / 360 * FLAT_WIDTH), FLAT_WIDTH - 1)
                table.append(line * FLAT_WIDTH + across)
        return table


def describe_stations(request: MapRequest) -> str:
    """Which antenna is where, and the power: a map means little without them."""
    heard = request.direction is Direction.HEARD
    own, others = request.transmit_antenna, request.receive_antenna
    if not heard:
        own, others = others, own
    here = own.kind.value
    if own.kind in DIRECTIONAL:
        here += f" at {own.bearing:.0f}°"
    there = others.kind.value
    if others.kind in DIRECTIONAL:
        fixed = others.bearing is not None
        there += f" at {others.bearing:.0f}°" if fixed else " aimed at the station"
    power = (
        f"{request.power_kw * 1000:,.4g} W"
        if request.power_kw < 1
        else (f"{request.power_kw:,.4g} kW")
    )
    path = ", long path" if request.long_path else ""
    return f"Station: {here}. Other places: {there}. {power}, sunspots {request.sunspots}{path}"


class WorldMap(QWidget):
    clicked = Signal(object)  # a Location

    def __init__(self) -> None:
        super().__init__()
        outlines = json.loads(OUTLINES.read_text(encoding="utf-8"))
        self._coast = [list(zip(line[1::2], line[0::2])) for line in outlines["coast"]]
        self._borders = [list(zip(line[1::2], line[0::2])) for line in outlines["borders"]]
        self.result: CoverageMap | None = None
        self.quantity = MapMetric.SNR
        self.projection = Projection.FLAT
        self.other_end: Location | None = None
        self.stale = False
        self._pointer: QPointF | None = None  # while it is over the map
        self._round: tuple[Location, _Round, list[int]] | None = None
        self._paths: dict[Location | None, tuple[QPainterPath, QPainterPath]] = {}
        self._field: tuple[CoverageMap, MapMetric, bytes] | None = None
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAccessibleName("Coverage map. Click a place to make it the other end of the path.")

    def minimumSizeHint(self) -> QSize:
        return QSize(480, 300)

    # What to show

    def show_map(self, result: CoverageMap | None, stale: bool) -> None:
        changed = result is not self.result or stale != self.stale
        self.result, self.stale = result, stale
        self.update()
        if changed and self._pointer is not None:
            self._show_hover()  # the pointer may be resting on the map

    def set_metric(self, metric: MapMetric) -> None:
        self.quantity = metric
        self.update()

    def set_projection(self, projection: Projection) -> None:
        self.projection = projection
        self.update()
        if self._pointer is not None:
            self._show_hover()

    def set_other_end(self, location: Location | None) -> None:
        self.other_end = location
        self.update()

    # Geometry

    def _map_rect(self, size: QSize) -> QRectF:
        width, height = size.width() - 8, size.height() - HEADER - LEGEND
        shape = 1 if self._is_round() else 2
        width = min(width, height * shape)
        return QRectF((size.width() - width) / 2, HEADER, width, width / shape)

    def _is_round(self) -> bool:
        return self.projection is Projection.ROUND and self.result is not None

    def _place(self, area: QRectF, latitude: float, longitude: float) -> QPointF:
        if self._is_round():
            x, y = self._centred()[0].place(latitude, longitude)
            return QPointF(
                area.center().x() + x * area.width() / 2, area.center().y() + y * area.height() / 2
            )
        return QPointF(
            area.left() + (longitude + 180) / 360 * area.width(),
            area.top() + (90 - latitude) / 180 * area.height(),
        )

    def location_at(self, point: QPointF) -> Location | None:
        area = self._map_rect(self.size())
        x = (point.x() - area.left()) / area.width()
        y = (point.y() - area.top()) / area.height()
        if not (0 <= x <= 1 and 0 <= y <= 1):
            return None
        if self._is_round():
            found = self._centred()[0].find(x * 2 - 1, y * 2 - 1)
            return Location(*found) if found else None
        return Location(90 - y * 180, x * 360 - 180)

    def _centred(self) -> tuple[_Round, list[int]]:
        station = self.result.request.station
        if self._round is None or self._round[0] != station:
            projection = _Round(station)
            self._round = (station, projection, projection.lookup())
        return self._round[1:]

    def _outline_paths(self) -> tuple[QPainterPath, QPainterPath]:
        """Coast and borders, in a 1 x 1 square."""
        key = self.result.request.station if self._is_round() else None
        if key not in self._paths:
            unit = QRectF(0, 0, 1, 1)
            self._paths = {
                key: tuple(
                    self._line_path(unit, lines, 0.15) for lines in (self._coast, self._borders)
                )
            }
        return self._paths[key]

    def _line_path(self, area: QRectF, lines: list, longest: float) -> QPainterPath:
        """Lines, broken where the projection tears them apart."""
        path = QPainterPath()
        for line in lines:
            last = None
            for latitude, longitude in line:
                point = self._place(area, latitude, longitude)
                if last is None or (point - last).manhattanLength() > longest * area.width():
                    path.moveTo(point)
                else:
                    path.lineTo(point)
                last = point
        return path

    # Painting

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        self.draw(painter, self.size(), theme_for(self.palette()), self.stale)

    def picture(self, size: QSize, theme: Theme, result: CoverageMap | None = None) -> QImage:
        """The map as an image, for export."""
        shown, self.result = self.result, result or self.result
        try:
            image = QImage(size, QImage.Format.Format_RGB888)
            painter = QPainter(image)
            painter.setFont(self.font())
            self.draw(painter, size, theme, False)
            painter.end()
            return image
        finally:
            self.result = shown

    def draw(self, painter: QPainter, size: QSize, theme: Theme, stale: bool) -> None:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.fillRect(0, 0, size.width(), size.height(), theme.surface)
        area = self._map_rect(size)
        if stale:
            painter.setOpacity(STALE_OPACITY)
        if self.result is not None:
            painter.drawImage(area, self._image(theme))
            self._draw_header(painter, size, theme)
            # The round map is narrower than its legend.
            left = min(area.left(), max(4.0, (size.width() - LEGEND_WIDTH) / 2))
            legend = QRectF(left, area.bottom(), size.width() - left, LEGEND)
            self._draw_legend(painter, legend, theme)
        self._draw_outlines(painter, area, theme)
        if self.result is not None:
            self._draw_day_night(painter, area, theme)
            self._draw_ends(painter, area, theme)

    def _image(self, theme: Theme) -> QImage:
        if self._field is None or self._field[:2] != (self.result, self.quantity):
            self._field = (self.result, self.quantity, field_image(self.result, self.quantity))
        data, width, height = self._field[2], FLAT_WIDTH, FLAT_HEIGHT
        if self._is_round():
            data = bytes(map((data + bytes([OUTSIDE])).__getitem__, self._centred()[1]))
            width = height = ROUND
        image = QImage(data, width, height, width, QImage.Format.Format_Indexed8)
        image.setColorTable(_colour_table(self.quantity.edges(self.result.request), _ramp(theme)))
        return image.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)

    def _draw_header(self, painter: QPainter, size: QSize, theme: Theme) -> None:
        request = self.result.request
        painter.setPen(theme.ink)
        painter.drawText(
            QRectF(4, 0, size.width() - 8, HEADER / 2),
            Qt.AlignmentFlag.AlignCenter,
            f"{request.direction.value}  {request.band.name}, {request.hour:02d} UTC, "
            f"{calendar.month_name[request.month]}. Monthly median prediction",
        )
        painter.setPen(theme.soft_ink)
        painter.drawText(
            QRectF(4, HEADER / 2 - 2, size.width() - 8, HEADER / 2),
            Qt.AlignmentFlag.AlignCenter,
            describe_stations(request),
        )

    def _draw_outlines(self, painter: QPainter, area: QRectF, theme: Theme) -> None:
        coast, borders = self._outline_paths()
        fit = QTransform(area.width(), 0, 0, area.height(), area.left(), area.top())
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(theme.axis, 0.6))
        painter.drawPath(fit.map(borders))
        painter.setPen(QPen(theme.soft_ink, 1))
        painter.drawPath(fit.map(coast))
        painter.setPen(QPen(theme.axis, 1))
        if self._is_round():
            painter.drawEllipse(area)
        else:
            painter.drawRect(area)

    def _draw_day_night(self, painter: QPainter, area: QRectF, theme: Theme) -> None:
        request = self.result.request
        line = self._line_path(area, [day_night_line(request.month, request.hour)], 0.5)
        painter.setPen(QPen(theme.ink, 1.2, Qt.PenStyle.DashLine))
        painter.drawPath(line)

    def _draw_ends(self, painter: QPainter, area: QRectF, theme: Theme) -> None:
        station = self.result.request.station
        painter.setPen(QPen(theme.surface, 2))
        painter.setBrush(theme.marker)
        painter.drawEllipse(self._place(area, station.latitude, station.longitude), 6, 6)
        if self.other_end is not None:
            point = self._place(area, self.other_end.latitude, self.other_end.longitude)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            for pen in (QPen(theme.surface, 5), QPen(theme.marker, 2.5)):
                painter.setPen(pen)
                painter.drawEllipse(point, 6, 6)

    def _draw_legend(self, painter: QPainter, area: QRectF, theme: Theme) -> None:
        edges, colours = self.quantity.edges(self.result.request), _ramp(theme)
        width = min(52.0, area.width() / 9)
        left, top = area.left(), area.top() + 6
        painter.setPen(Qt.PenStyle.NoPen)
        for number, colour in enumerate(colours):
            painter.setBrush(colour)
            painter.drawRect(QRectF(left + number * width, top, width - 1, 10))
        painter.setPen(theme.soft_ink)
        for number, edge in enumerate(edges, start=1):
            painter.drawText(
                QRectF(left + number * width - 30, top + 11, 60, 18),
                Qt.AlignmentFlag.AlignCenter,
                f"{edge:g}",
            )
        text = f"{self.quantity.value}, {self.quantity.unit}"
        if self.quantity is MapMetric.SNR:
            text += f" (needs {self.result.request.required_snr})"
        painter.drawText(
            QRectF(left + 6 * width + 8, top - 4, area.width() - 6 * width - 8, 18),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            text,
        )
        painter.drawText(
            QRectF(left + 6 * width + 8, top + 13, area.width() - 6 * width - 8, 18),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            "● station   ○ other end   - - day/night line",
        )

    # Mouse

    def describe(self, place: Location) -> str:
        """What the map says at a place. The numbers are those of the nearest point."""
        request = self.result.request
        point = self.result.nearest(place.latitude, place.longitude)
        km = distance_km(request.station, place)
        if request.long_path:
            km = LONG_WAY_ROUND_KM - km
        bearing = initial_bearing(request.station, place, request.long_path)
        return (
            f"{format_coordinates(place)}  {format_grid(place)}\n"
            f"{km:,.0f} km, bearing {round(bearing) % 360}°\n"
            "At the nearest calculated point:\n"
            f"{point.usability(request.required_reliability).value}: "
            f"{point.reliability * 100:.0f}% of days\n"
            f"Signal to noise {point.snr:.0f} dB in 1 Hz, signal {point.signal:.0f} dBW\n"
            f"MUF {point.muf:.1f} MHz, takeoff angle {point.angle:.1f}°"
        )

    def mouseMoveEvent(self, event) -> None:
        self._pointer = event.position()
        self._show_hover()

    def leaveEvent(self, event) -> None:
        self._pointer = None
        super().leaveEvent(event)

    def hideEvent(self, event) -> None:
        self._pointer = None
        super().hideEvent(event)

    def _show_hover(self) -> None:
        place = self.location_at(self._pointer)
        if place is None or self.result is None:
            QToolTip.hideText()
            return
        old = "Out of date\n" if self.stale else ""
        where = self.mapToGlobal(self._pointer).toPoint()
        QToolTip.showText(where, old + self.describe(place), self)

    def mousePressEvent(self, event) -> None:
        place = self.location_at(event.position())
        if place is not None and event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(place)
