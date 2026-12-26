"""Tool library: persistence, unit conversion, applying to toolpath params."""

import json

import pytest

from tests._helpers import cut_params
from snakekam.document import Document
from snakekam.toolbase import (Tool, ToolLibrary, apply_tool, default_tools,
                               tool_from_params)


def test_missing_file_gives_defaults_and_save_roundtrip(tmp_path):
    p = tmp_path / "sub" / "tools.json"
    lib = ToolLibrary.load(p)
    assert len(lib) == len(default_tools())
    t = lib.add(Tool("V-bit 60°", 6.35, "mm", kind="v-bit", feedrate=900))
    lib.save()
    again = ToolLibrary.load(p)
    assert [x.name for x in again] == [x.name for x in lib]
    assert again.get(t.id).feedrate == 900
    assert json.loads(p.read_text())["version"] == 1


def test_corrupt_file_raises(tmp_path):
    p = tmp_path / "tools.json"
    p.write_text("{not json")
    with pytest.raises(ValueError):
        ToolLibrary.load(p)


def test_env_override(tmp_path, monkeypatch):
    monkeypatch.setenv("SNAKEKAM_TOOLS", str(tmp_path / "x.json"))
    lib = ToolLibrary.load()
    assert lib.path == tmp_path / "x.json"


def test_apply_tool_converts_units_and_keeps_other_fields():
    tool = Tool("1/4", 0.25, "in", feedrate=40, plungerate=10, stepover=0.5,
                stepdown=0.05, safetyheight=0.2)
    base = cut_params(unit="mm", targetdepth=-6, name="pocket 1", outside=False, dir=2)
    p = apply_tool(base, tool)
    assert p.tooldiameter == pytest.approx(6.35)
    assert p.feedrate == pytest.approx(40 * 25.4)
    assert p.stepover == 0.5
    assert p.stepdown == pytest.approx(1.27)
    assert p.safetyheight == pytest.approx(5.08)
    assert (p.targetdepth, p.name, p.outside, p.dir) == (-6, "pocket 1", False, 2)
    assert p.tool_id == tool.id


def test_per_toolpath_override_does_not_touch_library():
    lib = ToolLibrary(default_tools())
    tool = lib.tools[0]
    doc = Document("in")
    from snakekam.geometry.shapes import rectangle
    ids = doc.add_paths([rectangle(2, 2)])
    params = apply_tool(cut_params(name="p"), tool)
    tp = doc.generate("profile", params, ids)
    from dataclasses import replace
    doc.update_toolpath(tp, params=replace(tp.params, feedrate=99))
    assert tp.params.feedrate == 99 and tp.params.tool_id == tool.id
    assert lib.get(tool.id).feedrate == 30


def test_edit_helpers():
    lib = ToolLibrary([Tool("a", 1), Tool("b", 3), Tool("c", 2)])
    d = lib.duplicate(lib.tools[0].id)
    assert lib.tools[1] is d and d.name == "a (copy)"
    lib.move(d.id, 10)
    assert lib.tools[-1] is d
    lib.remove(d.id)
    assert [t.name for t in lib.sorted_by_diameter()] == ["a", "c", "b"]
    t = tool_from_params(cut_params(tooldiameter=3, feedrate=500, unit="mm"))
    assert t.diameter == 3 and t.unit == "mm"
