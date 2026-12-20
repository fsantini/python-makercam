"""Transport dock for the tool-movement simulation: play/pause, scrubber,
speed and an X/Y/Z + move-type readout.  Dumb about Document/G-code: it only
knows a ``Simulation`` and emits ``distanceChanged``.
"""

from __future__ import annotations

from PySide6.QtCore import QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QDockWidget, QDoubleSpinBox, QHBoxLayout, QLabel, QSlider, QToolButton,
    QVBoxLayout, QWidget,
)

from . import icons
from .simulation import Simulation

SLIDER_STEPS = 1000
TICK_MS = 33


class SimulationPanel(QDockWidget):
    distanceChanged = Signal(float)

    def __init__(self, parent=None):
        super().__init__("Simulation", parent)
        self.setObjectName("simulationDock")
        self.setAllowedAreas(Qt.BottomDockWidgetArea | Qt.TopDockWidgetArea)
        container = QWidget(self)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(10, 8, 10, 8)

        row = QHBoxLayout()
        self.play_button = QToolButton(container)
        self.play_button.setCheckable(True)
        self.play_button.setToolTip("Play / pause (Space)")
        self.play_button.toggled.connect(self._on_play_toggled)
        row.addWidget(self.play_button)
        self.stop_button = QToolButton(container)
        self.stop_button.setToolTip("Rewind")
        self.stop_button.clicked.connect(self.rewind)
        row.addWidget(self.stop_button)
        row.addWidget(QLabel("Speed", container))
        self.speed_spin = QDoubleSpinBox(container)
        self.speed_spin.setRange(0.1, 500.0)
        self.speed_spin.setSingleStep(0.5)
        self.speed_spin.setValue(1.0)
        self.speed_spin.setSuffix(" ×")
        row.addWidget(self.speed_spin)
        row.addStretch(1)
        self.type_label = QLabel("", container)
        self.type_label.setObjectName("heading")
        row.addWidget(self.type_label)
        self.readout_label = QLabel("", container)
        row.addWidget(self.readout_label)
        layout.addLayout(row)

        self.slider = QSlider(Qt.Horizontal, container)
        self.slider.setRange(0, SLIDER_STEPS)
        self.slider.valueChanged.connect(self._on_slider_changed)
        layout.addWidget(self.slider)
        self.setWidget(container)

        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._on_tick)
        self._simulation: Simulation | None = None
        self._distance = 0.0
        self._updating_slider = False
        self.refresh_icons()

    def refresh_icons(self) -> None:
        self.play_button.setIcon(icons.icon("pause" if self.play_button.isChecked() else "simulate"))
        self.stop_button.setIcon(icons.icon("stop"))

    def set_simulation(self, simulation: Simulation | None) -> None:
        self._timer.stop()
        self.play_button.blockSignals(True)
        self.play_button.setChecked(False)
        self.play_button.blockSignals(False)
        self.refresh_icons()
        self._simulation = simulation
        self._set_distance(0.0)

    def is_playing(self) -> bool:
        return self._timer.isActive()

    def toggle_play(self) -> None:
        self.play_button.toggle()

    def rewind(self) -> None:
        self.play_button.setChecked(False)
        self._set_distance(0.0)

    def _set_distance(self, distance: float) -> None:
        sim = self._simulation
        total = sim.total_length if sim is not None else 0.0
        distance = max(0.0, min(distance, total))
        self._distance = distance
        self._updating_slider = True
        try:
            self.slider.setValue(0 if total <= 0 else round(distance / total * SLIDER_STEPS))
        finally:
            self._updating_slider = False
        self._update_readout()
        self.distanceChanged.emit(distance)

    def _update_readout(self) -> None:
        sim = self._simulation
        if sim is None or sim.move_count == 0:
            self.readout_label.setText("no simulation")
            self.type_label.setText("")
            return
        x, y, z, kind = sim.position_at(self._distance)
        self.type_label.setText(kind.upper())
        self.readout_label.setText(
            f"X {x:.3f}   Y {y:.3f}   Z {z:.3f}   ({self._distance:.2f} / {sim.total_length:.2f})")

    def distance(self) -> float:
        return self._distance

    def _on_slider_changed(self, value: int) -> None:
        if self._updating_slider or self._simulation is None:
            return
        distance = (value / SLIDER_STEPS) * self._simulation.total_length
        self._distance = distance
        self._update_readout()
        self.distanceChanged.emit(distance)

    def _on_play_toggled(self, checked: bool) -> None:
        if checked:
            if self._simulation is None or self._simulation.total_length <= 0:
                self.play_button.setChecked(False)
                return
            if self._distance >= self._simulation.total_length:
                self._set_distance(0.0)
            self._timer.start()
        else:
            self._timer.stop()
        self.refresh_icons()

    def _on_tick(self) -> None:
        if self._simulation is None:
            self._timer.stop()
            return
        step = self.speed_spin.value() * (TICK_MS / 1000.0)
        new_distance = self._distance + step
        if new_distance >= self._simulation.total_length:
            self._set_distance(self._simulation.total_length)
            self.play_button.setChecked(False)
        else:
            self._set_distance(new_distance)
