"""Transport bar for the tool-movement simulation: play/pause, scrubber,
speed (1x = real machine time) and an X/Y/Z + move-type + time readout.  Dumb about Document/G-code: it only
knows a ``Simulation`` and emits ``distanceChanged``.
"""

from __future__ import annotations

from PySide6.QtCore import QElapsedTimer, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QDoubleSpinBox, QHBoxLayout, QLabel, QSlider, QToolButton,
    QVBoxLayout, QWidget,
)

from . import icons
from .simulation import Simulation

SLIDER_STEPS = 1000
TICK_MS = 33
SPEED_PRESETS = (1, 5, 20, 100)


def format_time(seconds: float) -> str:
    """``m:ss``, or ``h:mm:ss`` from one hour up."""
    s = int(round(seconds))
    h, m, s = s // 3600, s // 60 % 60, s % 60
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


class SimulationPanel(QWidget):
    distanceChanged = Signal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)

        row = QHBoxLayout()
        self.play_button = QToolButton(self)
        self.play_button.setCheckable(True)
        self.play_button.setToolTip("Play / pause (Space)")
        self.play_button.toggled.connect(self._on_play_toggled)
        row.addWidget(self.play_button)
        self.stop_button = QToolButton(self)
        self.stop_button.setToolTip("Rewind")
        self.stop_button.clicked.connect(self.rewind)
        row.addWidget(self.stop_button)
        row.addWidget(QLabel("Speed", self))
        self.speed_spin = QDoubleSpinBox(self)
        self.speed_spin.setRange(0.1, 500.0)
        self.speed_spin.setSingleStep(0.5)
        self.speed_spin.setValue(1.0)
        self.speed_spin.setSuffix(" ×")
        self.speed_spin.setToolTip("Playback speed: 1 × is real machine time")
        row.addWidget(self.speed_spin)
        self.preset_buttons: list[QToolButton] = []
        for preset in SPEED_PRESETS:
            button = QToolButton(self)
            button.setText(f"{preset}×")
            button.setToolTip(f"Play at {preset} × real machine time")
            button.clicked.connect(lambda _=False, v=preset: self.speed_spin.setValue(v))
            row.addWidget(button)
            self.preset_buttons.append(button)
        row.addStretch(1)
        self.type_label = QLabel("", self)
        self.type_label.setObjectName("heading")
        row.addWidget(self.type_label)
        self.readout_label = QLabel("", self)
        row.addWidget(self.readout_label)
        layout.addLayout(row)

        self.slider = QSlider(Qt.Horizontal, self)
        self.slider.setRange(0, SLIDER_STEPS)
        self.slider.valueChanged.connect(self._on_slider_changed)
        layout.addWidget(self.slider)

        self._timer = QTimer(self)
        self._timer.setInterval(TICK_MS)
        self._timer.timeout.connect(self._on_tick)
        self._clock = QElapsedTimer()  # real time since the last tick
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
            f"X {x:.3f}   Y {y:.3f}   Z {z:.3f}   ({self._distance:.2f} / {sim.total_length:.2f})   "
            f"{format_time(sim.time_at(self._distance))} / {format_time(sim.total_time)}")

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
            self._clock.start()
            self._timer.start()
        else:
            self._timer.stop()
        self.refresh_icons()

    def _on_tick(self) -> None:
        if self._simulation is None:
            self._timer.stop()
            return
        # Measured, not TICK_MS: slow redraws must not slow the machine down.
        self._advance(self._clock.restart() / 1000.0)

    def _advance(self, seconds: float) -> None:
        """Play ``seconds`` of wall-clock time at the current speed."""
        sim = self._simulation
        new_time = sim.time_at(self._distance) + seconds * self.speed_spin.value()
        new_distance = sim.distance_at(new_time)
        if new_time >= sim.total_time:
            self._set_distance(sim.total_length)
            self.play_button.setChecked(False)
        else:
            self._set_distance(new_distance)
