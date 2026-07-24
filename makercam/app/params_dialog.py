"""QDialog to edit CutParams before running a CAM operation."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox,
    QFormLayout, QLineEdit, QSpinBox, QVBoxLayout,
)

from ..cam.params import CutParams


def _spin(value: float, minimum=-1e6, maximum=1e6, decimals=4, step=0.01) -> QDoubleSpinBox:
    box = QDoubleSpinBox()
    box.setDecimals(decimals)
    box.setRange(minimum, maximum)
    box.setSingleStep(step)
    box.setValue(value)
    return box


class CutParamsDialog(QDialog):
    """Edits a CutParams instance; fields relevant to ``op`` are enabled."""

    def __init__(self, op: str, params: CutParams | None = None, parent=None):
        super().__init__(parent)
        self.op = op
        params = params or CutParams()
        self.setWindowTitle(f"{op.capitalize()} parameters")

        layout = QVBoxLayout(self)
        form = QFormLayout()
        layout.addLayout(form)

        self.tool = _spin(params.tooldiameter, 0.001, 100, 4, 0.01)
        form.addRow("Tool diameter", self.tool)

        self.depth = _spin(params.targetdepth, -100, 100, 4, 0.01)
        form.addRow("Target depth", self.depth)

        self.stepdown = _spin(params.stepdown, 0.001, 100, 4, 0.01)
        form.addRow("Stepdown", self.stepdown)

        self.stepover = _spin(params.stepover, 0.01, 1.0, 2, 0.05)
        form.addRow("Stepover (fraction)", self.stepover)
        self.stepover.setEnabled(op == "pocket")

        self.feed = _spin(params.feedrate, 0.1, 100000, 2, 1.0)
        form.addRow("Feed rate", self.feed)

        self.plunge = _spin(params.plungerate, 0.1, 100000, 2, 1.0)
        form.addRow("Plunge rate", self.plunge)

        self.safety = _spin(params.safetyheight, -100, 100, 4, 0.01)
        form.addRow("Safety height", self.safety)

        self.surface = _spin(params.stocksurface, -100, 100, 4, 0.01)
        form.addRow("Stock surface", self.surface)

        self.roughing = _spin(params.roughingclearance, 0, 100, 4, 0.01)
        form.addRow("Roughing clearance", self.roughing)

        self.outside = QCheckBox("Cut outside")
        self.outside.setChecked(params.outside)
        self.outside.setEnabled(op == "profile")
        form.addRow(self.outside)

        self.center = QCheckBox("Center only")
        self.center.setChecked(params.center)
        self.center.setEnabled(op == "drill")
        form.addRow(self.center)

        self.spacing = _spin(params.spacing, 0, 100, 4, 0.01)
        self.spacing.setEnabled(op == "drill")
        form.addRow("Drill spacing", self.spacing)

        self.direction = QComboBox()
        self.direction.addItem("Climb (CCW)", 1)
        self.direction.addItem("Conventional (CW)", 2)
        self.direction.setCurrentIndex(0 if params.dir == 1 else 1)
        form.addRow("Direction", self.direction)

        self.name = QLineEdit(params.name)
        form.addRow("Name", self.name)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def params(self) -> CutParams:
        return CutParams(
            safetyheight=self.safety.value(),
            stocksurface=self.surface.value(),
            targetdepth=self.depth.value(),
            stepdown=self.stepdown.value(),
            feedrate=self.feed.value(),
            plungerate=self.plunge.value(),
            stepover=self.stepover.value(),
            tooldiameter=self.tool.value(),
            roughingclearance=self.roughing.value(),
            outside=self.outside.isChecked(),
            center=self.center.isChecked(),
            spacing=self.spacing.value(),
            dir=self.direction.currentData(),
            name=self.name.text() or "cut",
        )
