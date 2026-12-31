"""Choose an antenna. Only the values its type uses are shown."""

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QSpinBox, QWidget

from hfpredictor.model.circuit import Antenna, AntennaKind

_DIRECTIONAL = {AntennaKind.DIPOLE, AntennaKind.YAGI}


class AntennaInput(QWidget):
    changed = Signal()

    def __init__(self, name: str):
        super().__init__()
        self.kind = QComboBox()
        for kind in AntennaKind:
            self.kind.addItem(kind.value, kind)
        self.kind.setAccessibleName(name)
        self.height_m = QDoubleSpinBox(minimum=1, maximum=100, value=10, decimals=1, suffix=" m")
        self.elements = QSpinBox(minimum=2, maximum=10, value=3)
        self.gain = QDoubleSpinBox(minimum=-30, maximum=30, value=0, decimals=1, suffix=" dBi")
        self.aimed = QCheckBox("Point at the other end")
        self.aimed.setChecked(True)
        self.bearing = QSpinBox(minimum=0, maximum=359, suffix="°", wrapping=True)

        self._form = QFormLayout(self)
        self._form.setContentsMargins(0, 0, 0, 0)
        self._form.addRow(self.kind)
        self._form.addRow("Height", self.height_m)
        self._form.addRow("Elements", self.elements)
        self._form.addRow("Gain", self.gain)
        self._form.addRow(self.aimed)
        self._form.addRow("Direction", self.bearing)

        self.kind.currentIndexChanged.connect(self._changed)
        self.aimed.toggled.connect(self._changed)
        for box in (self.height_m, self.elements, self.gain, self.bearing):
            box.valueChanged.connect(self._changed)
        self._changed()

    def antenna(self) -> Antenna:
        """Values the type does not use stay at their defaults."""
        kind = self.kind.currentData()
        values = {}
        if kind in _DIRECTIONAL:
            values["height_m"] = self.height_m.value()
            values["bearing"] = None if self.aimed.isChecked() else float(self.bearing.value())
        if kind is AntennaKind.YAGI:
            values["elements"] = self.elements.value()
        if kind is AntennaKind.FIXED:
            values["gain_dbi"] = self.gain.value()
        return Antenna(kind, **values)

    def set_antenna(self, antenna: Antenna) -> None:
        self.kind.setCurrentIndex(self.kind.findData(antenna.kind))
        self.height_m.setValue(antenna.height_m)
        self.elements.setValue(antenna.elements)
        self.gain.setValue(antenna.gain_dbi)
        self.aimed.setChecked(antenna.bearing is None)
        self.bearing.setValue(round(antenna.bearing or 0) % 360)

    def _changed(self) -> None:
        kind = self.kind.currentData()
        directional = kind in _DIRECTIONAL
        self._form.setRowVisible(self.height_m, directional)
        self._form.setRowVisible(self.elements, kind is AntennaKind.YAGI)
        self._form.setRowVisible(self.gain, kind is AntennaKind.FIXED)
        self._form.setRowVisible(self.aimed, directional)
        self._form.setRowVisible(self.bearing, directional and not self.aimed.isChecked())
        self.changed.emit()
