"""The defaults table and the rule that sizes always come with a unit."""

import pytest

from snakekam.cam.params import CutParams, GcodeConfig, default_params
from snakekam.defaults import DEFAULTS
from snakekam.document import Document
from snakekam.geometry import shapes
from snakekam.units import convert_params
from tests._helpers import cut_params


@pytest.mark.parametrize("name", DEFAULTS)
def test_mm_and_inch_defaults_are_physically_similar(name):
    """Catches cm (or inch) numbers used as mm: the tab width was once 0.5 mm
    against 0.25 in, a ratio of 12.7."""
    mm, inch = DEFAULTS[name]["mm"], DEFAULTS[name]["in"] * 25.4
    assert 1 / 5 < mm / inch < 5


def test_the_unit_is_never_implied():
    for make in (Document, GcodeConfig, CutParams,
                 lambda: CutParams(unit="mm"), lambda: shapes.circle(1, (0, 0)).bounds()):
        with pytest.raises(TypeError):
            make()
    for bad in ("cm", "", None):
        with pytest.raises(ValueError):
            Document(bad)
        with pytest.raises(ValueError):
            GcodeConfig(bad)
        with pytest.raises(ValueError):
            cut_params(unit=bad)


def test_gcode_config_follows_the_unit():
    assert (GcodeConfig("mm").precision, GcodeConfig("mm").tolerance) == (3, 0.025)
    assert (GcodeConfig("in").precision, GcodeConfig("in").tolerance) == (4, 0.001)


def test_parameters_in_the_wrong_unit_are_refused():
    doc = Document("mm")
    ids = doc.add_paths([shapes.rectangle(50, 50)])
    inch = default_params("profile", "in")
    undo = len(doc._undo)
    with pytest.raises(ValueError, match="document is in 'mm'"):
        doc.generate("profile", inch, ids)
    tp = doc.generate("profile", convert_params(inch, "mm"), ids)
    assert tp.params.unit == "mm" and tp.params.tooldiameter == pytest.approx(3.175)
    with pytest.raises(ValueError):
        doc.update_toolpath(tp, params=inch)
    assert len(doc._undo) == undo + 1       # refused calls leave no undo step
    doc.set_unit("in")
    assert tp.params.unit == "in"


def test_clipboard_keeps_its_size_when_a_unit_switch_is_undone():
    doc = Document("mm")
    doc.set_selection(doc.add_paths([shapes.rectangle(50, 50)]))
    doc.copy_selected()
    doc.set_unit("in", record=True)
    doc.undo()
    x0, _, x1, _ = doc.bounds(doc.paste())
    assert doc.unit == "mm" and x1 - x0 == pytest.approx(50)
