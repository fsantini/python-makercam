"""Small shared widget factories (unit-aware spin boxes)."""

from __future__ import annotations

from PySide6.QtWidgets import QDoubleSpinBox, QSpinBox


def decimals_for(unit: str) -> int:
    return 5 if unit == "in" else 3


def length_spin(unit: str, value: float = 0.0, minimum: float = -10000.0,
                maximum: float = 10000.0) -> QDoubleSpinBox:
    box = QDoubleSpinBox()
    box.setKeyboardTracking(False)
    box.setDecimals(decimals_for(unit))
    box.setRange(minimum, maximum)
    box.setSingleStep(0.01 if unit == "in" else 0.5)
    box.setSuffix(f" {unit}")
    box.setValue(value)
    box.setAccelerated(True)
    return box


def rate_spin(unit: str, value: float = 0.0) -> QDoubleSpinBox:
    box = QDoubleSpinBox()
    box.setKeyboardTracking(False)
    box.setDecimals(2)
    box.setRange(0.0, 1e6)
    box.setSingleStep(1.0 if unit == "in" else 50.0)
    box.setSuffix(f" {unit}/min")
    box.setValue(value)
    return box


def percent_spin(value: float = 0.0, minimum: float = 0.0, maximum: float = 1000.0,
                 decimals: int = 1) -> QDoubleSpinBox:
    box = QDoubleSpinBox()
    box.setKeyboardTracking(False)
    box.setDecimals(decimals)
    box.setRange(minimum, maximum)
    box.setSuffix(" %")
    box.setValue(value)
    return box


def number_spin(value: float = 0.0, minimum: float = -1e6, maximum: float = 1e6,
                decimals: int = 3, suffix: str = "") -> QDoubleSpinBox:
    box = QDoubleSpinBox()
    box.setKeyboardTracking(False)
    box.setDecimals(decimals)
    box.setRange(minimum, maximum)
    if suffix:
        box.setSuffix(suffix)
    box.setValue(value)
    return box


def int_spin(value: int = 0, minimum: int = 0, maximum: int = 100000,
             suffix: str = "") -> QSpinBox:
    box = QSpinBox()
    box.setKeyboardTracking(False)
    box.setRange(minimum, maximum)
    if suffix:
        box.setSuffix(suffix)
    box.setValue(value)
    return box
