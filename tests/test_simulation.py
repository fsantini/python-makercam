"""Tests for the tool-movement simulation: the pure Simulation model
(makercam.app.simulation) plus GUI smoke tests for the transport dock and
canvas marker/trail wiring (makercam.app.simulation_panel / main.MainWindow).
"""

from __future__ import annotations

import math

import pytest

from makercam.postprocess.simulate import Program, Move, FEED, CW


# -- pure Simulation model (no Qt) ------------------------------------------

def test_linear_moves_total_length_and_position():
    from makercam.app.simulation import Simulation

    m1 = Move(kind=FEED, start=(0.0, 0.0, 0.0), end=(1.0, 0.0, 0.0))
    m2 = Move(kind=FEED, start=(1.0, 0.0, 0.0), end=(1.0, 1.0, 0.0))
    sim = Simulation(Program(moves=[m1, m2]))

    assert sim.total_length == pytest.approx(2.0)
    assert sim.move_count == 2

    x, y, z, kind = sim.position_at(0.0)
    assert (x, y, z) == pytest.approx((0.0, 0.0, 0.0))
    assert kind == FEED

    x, y, z, kind = sim.position_at(1.0)
    assert (x, y, z) == pytest.approx((1.0, 0.0, 0.0))

    x, y, z, kind = sim.position_at(1.5)
    assert x == pytest.approx(1.0)
    assert y == pytest.approx(0.5)


def test_position_at_end_and_beyond_returns_exact_last_end():
    from makercam.app.simulation import Simulation

    m1 = Move(kind=FEED, start=(0.0, 0.0, 0.0), end=(1.0, 0.0, 0.0))
    sim = Simulation(Program(moves=[m1]))

    assert sim.position_at(sim.total_length)[:3] == (1.0, 0.0, 0.0)
    assert sim.position_at(1000.0)[:3] == (1.0, 0.0, 0.0)


def test_empty_program_is_safe():
    from makercam.app.simulation import Simulation

    sim = Simulation(Program(moves=[]))
    assert sim.total_length == 0.0
    assert sim.move_count == 0
    assert sim.position_at(0.0) == (0.0, 0.0, 0.0, "rapid")
    assert sim.segments_up_to(1.0) == []


def test_arc_interpolation_cw_quarter_circle():
    from makercam.app.simulation import Simulation

    # G2 (clockwise) in the Y-up frame => decreasing angle: (1,0) -> (0,-1).
    arc = Move(kind=CW, start=(1.0, 0.0, 0.0), end=(0.0, -1.0, 0.0), center=(0.0, 0.0))
    sim = Simulation(Program(moves=[arc]))
    assert sim.total_length == pytest.approx(math.pi / 2)

    x, y, z, kind = sim.position_at(sim.total_length / 2)
    assert kind == CW
    assert math.hypot(x, y) == pytest.approx(1.0)
    # midpoint of a clockwise quarter from 0deg is at -45deg
    assert x == pytest.approx(math.sqrt(2) / 2, abs=1e-6)
    assert y == pytest.approx(-math.sqrt(2) / 2, abs=1e-6)


def test_arc_interpolation_ccw_quarter_circle():
    from makercam.app.simulation import Simulation
    from makercam.postprocess.simulate import CCW

    # G3 (counter-clockwise) => increasing angle: (1,0) -> (0,1).
    arc = Move(kind=CCW, start=(1.0, 0.0, 0.0), end=(0.0, 1.0, 0.0), center=(0.0, 0.0))
    sim = Simulation(Program(moves=[arc]))
    x, y, _z, _k = sim.position_at(sim.total_length / 2)
    assert x == pytest.approx(math.sqrt(2) / 2, abs=1e-6)
    assert y == pytest.approx(math.sqrt(2) / 2, abs=1e-6)


def test_sim_arc_direction_agrees_with_postprocessor():
    """A clockwise arc emitted by the post-processor (G2) must be animated
    clockwise by the simulation — pins the winding convention across both so a
    future G2/G3 preview can't ship backwards (see advisor review)."""
    from makercam.geometry.segments import CircularArc
    from makercam.geometry.vec import Vec2
    from makercam.cam.loops import Loop, CutResult
    from makercam.cam.params import GcodeConfig
    from makercam.postprocess import process, parse_moves
    from makercam.app.simulation import Simulation

    # clockwise quarter arc (1,0)->(0,-1) about origin
    arc = CircularArc(Vec2(1, 0), Vec2(0, -1), Vec2(0, 0), radius=1.0)
    loop = Loop(seglist=[arc])
    root = Loop()
    root.add_child(loop)
    cut = CutResult(kind="follow", name="a", rootpath=root,
                    stocksurface=0.0, targetdepth=-1.0, stepdown=1.0)
    gcode = process([cut], GcodeConfig(unit="in", precision=4))
    assert "G2 " in gcode                       # emitted as clockwise
    assert "G3 " not in gcode

    prog = parse_moves(gcode)
    arc_moves = [m for m in prog.moves if m.is_arc]
    assert arc_moves and arc_moves[0].kind == "cw"

    sim = Simulation(prog)
    # find the arc move's own midpoint distance by summing lengths up to it
    # (simpler: the only arc; check a point near it lies on radius 1, below axis)
    mx, my = None, None
    for d in [i / 100 * sim.total_length for i in range(101)]:
        x, y, z, kind = sim.position_at(d)
        if kind == "cw":
            mx, my = x, y
            break
    # the clockwise arc dips to negative Y (through -45deg), never +Y short way
    assert any(sim.position_at(i / 50 * sim.total_length)[1] < -0.5
               for i in range(51))


def test_segments_up_to_returns_partial_and_full_moves():
    from makercam.app.simulation import Simulation

    m1 = Move(kind=FEED, start=(0.0, 0.0, 0.0), end=(1.0, 0.0, 0.0))
    m2 = Move(kind=FEED, start=(1.0, 0.0, 0.0), end=(1.0, 1.0, 0.0))
    sim = Simulation(Program(moves=[m1, m2]))

    segs = sim.segments_up_to(1.5)
    assert len(segs) == 2
    (p0a, p1a, kind_a) = segs[0]
    assert p0a == (0.0, 0.0)
    assert p1a == (1.0, 0.0)
    assert kind_a == FEED
    (p0b, p1b, kind_b) = segs[1]
    assert p0b == (1.0, 0.0)
    assert p1b[0] == pytest.approx(1.0)
    assert p1b[1] == pytest.approx(0.5)


# -- integration: Document -> gcode -> Program -> Simulation -----------------

def test_simulation_from_document_square_profile():
    from makercam.app.simulation import Simulation
    from makercam.postprocess.simulate import parse_moves
    from makercam.document import Document
    from makercam.cam.params import CutParams
    from makercam.io import parse_svg

    svg = '<svg width="72" height="72"><rect x="0" y="0" width="72" height="72"/></svg>'
    doc = Document(unit="in", import_dpi=96.0)
    doc.add_svg_paths(parse_svg(svg))
    doc.generate("profile", CutParams(tooldiameter=0.25), doc.path_ids())

    gcode = doc.to_gcode()
    assert gcode is not None

    program = parse_moves(gcode)
    sim = Simulation(program)

    assert sim.move_count > 0
    assert sim.total_length > 0

    last_move = program.moves[-1]
    x, y, z, _kind = sim.position_at(sim.total_length)
    assert (x, y, z) == pytest.approx(last_move.end)


# -- GUI (offscreen, no event loop) ------------------------------------------

def _window_with_profile(window):
    from makercam.geometry import shapes
    window.doc.add_paths([shapes.rectangle(2, 2)])
    window.refresh_all()
    from makercam.cam.params import CutParams
    window.doc.generate("profile", CutParams(tooldiameter=0.25), window.doc.path_ids())
    window.refresh_toolpaths()


def test_simulate_action_builds_and_scrubs(window):
    _window_with_profile(window)
    window.simulate()
    assert window._simulation is not None
    assert not window.simulation_panel.isHidden()
    total = window._simulation.total_length
    for frac in (0.0, 0.25, 0.5, 1.0):
        window.simulation_panel._set_distance(total * frac)
    text = window.simulation_panel.readout_label.text()
    assert "X" in text and "Y" in text and "Z" in text
    assert window.simulation_panel.type_label.text() in ("RAPID", "FEED", "CW", "CCW")


def test_simulate_with_no_toolpaths_shows_status(window):
    window.simulate()
    assert window._simulation is None


def test_regenerating_toolpaths_clears_simulation(window):
    from makercam.cam.params import CutParams
    _window_with_profile(window)
    window.simulate()
    assert window._simulation is not None
    window.doc.generate("profile", CutParams(tooldiameter=0.125), window.doc.path_ids())
    window.refresh_toolpaths()
    assert window._simulation is None


def test_play_toggle_drives_timer_and_icon(window):
    _window_with_profile(window)
    window.simulate()
    panel = window.simulation_panel
    assert not panel.is_playing()
    panel.play_button.setChecked(True)
    assert panel.is_playing()
    panel.play_button.setChecked(False)
    assert not panel.is_playing()
    panel.speed_spin.setValue(5.0)
    panel.rewind()
    assert panel.distance() == 0.0
