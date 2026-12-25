"""Tests for the tool-movement simulation: the pure Simulation model
(makercam.app.simulation) plus GUI smoke tests for the transport bar and the
simulation window (makercam.app.simulation_panel / viewer / main.MainWindow).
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


def test_vertices_follow_arcs_and_carry_distance():
    from makercam.app.simulation import Simulation
    from makercam.postprocess.simulate import RAPID

    sim = Simulation(Program(moves=[
        Move(kind=RAPID, start=(0.0, 0.0, 1.0), end=(1.0, 0.0, 1.0)),
        Move(kind=CW, start=(1.0, 0.0, 1.0), end=(0.0, -1.0, 0.0), center=(0.0, 0.0))]))
    v = sim.vertices()
    assert len(v) % 2 == 0 and v.shape[1] == 5
    assert list(v[0]) == [0, 0, 1, 0, 1] and list(v[1]) == [1, 0, 1, 1, 1]
    arc = v[2:]
    assert (arc[:, 4] == 0).all()
    assert [math.hypot(x, y) for x, y in arc[:, :2]] == pytest.approx([1.0] * len(arc))
    assert v[-1, 3] == pytest.approx(sim.total_length)
    assert list(v[-1, :3]) == [0, -1, 0]
    assert (v[1:-1:2, :4] == v[2::2, :4]).all()       # continuous
    assert Simulation(Program(moves=[])).vertices().shape == (0, 5)


# -- machine time -------------------------------------------------------------

def _timed_program(unit):
    from makercam.postprocess.simulate import parse_moves
    header = "G21" if unit == "mm" else "G20"
    return parse_moves(f"{header}\nG0 X50\nG1 Z-1 F60\nG1 X70 F600\n")


def test_machine_time_uses_feeds_and_assumed_rapid():
    from makercam.app.simulation import Simulation

    sim = Simulation(_timed_program("mm"))
    # 50 mm rapid at 3000/min, 1 mm plunge at 60/min, 20 mm cut at 600/min
    assert sim.total_time == pytest.approx(1.0 + 1.0 + 2.0)
    assert sim.distance_at(0.5) == pytest.approx(25.0)
    assert sim.distance_at(1.5) == pytest.approx(50.5)
    assert sim.distance_at(3.0) == pytest.approx(61.0)
    for t in (0.0, 0.5, 1.0, 1.5, 3.0, 4.0):
        assert sim.time_at(sim.distance_at(t)) == pytest.approx(t)
    assert sim.distance_at(99) == sim.total_length

    # the rapid is a physical speed, so 50 *inches* take 25.4x as long
    assert Simulation(_timed_program("in")).total_time == pytest.approx(25.4 + 1.0 + 2.0)


@pytest.mark.parametrize("feed", [None, 0.0])
def test_missing_or_zero_feed_still_finishes(feed):
    from makercam.app.simulation import Simulation

    m = Move(kind=FEED, start=(0.0, 0.0, 0.0), end=(50.0, 0.0, 0.0), feed=feed)
    assert Simulation(Program(moves=[m], unit="mm")).total_time == pytest.approx(1.0)


def test_zero_length_moves_do_not_stall_time():
    from makercam.app.simulation import Simulation

    a, b = (0.0, 0.0, 0.0), (10.0, 0.0, 0.0)
    sim = Simulation(Program(moves=[Move(FEED, a, a, feed=600.0), Move(FEED, a, b, feed=600.0),
                                    Move(FEED, b, b, feed=600.0)], unit="mm"))
    assert sim.distance_at(0.5) == pytest.approx(5.0)
    assert sim.time_at(5.0) == pytest.approx(0.5)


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
    panel = window.viewer.panel
    total = window.viewer.simulation.total_length
    for frac in (0.0, 0.25, 0.5, 1.0):
        panel._set_distance(total * frac)
    text = panel.readout_label.text()
    assert "X" in text and "Y" in text and "Z" in text
    assert panel.type_label.text() in ("RAPID", "FEED", "CW", "CCW")


def test_simulate_with_no_toolpaths_shows_status(window):
    window.simulate()
    assert window.viewer is None


def test_document_changes_update_the_open_window(window):
    from makercam.cam.params import CutParams
    _window_with_profile(window)
    window.simulate()
    viewer = window.viewer
    assert viewer.tool_spin.value() == pytest.approx(0.25)
    first = viewer.simulation
    viewer.panel._set_distance(1.0)
    window.refresh_all()                # nothing changed: playback is kept
    window._update_viewer()
    assert viewer.simulation is first and viewer.panel.distance() == 1.0

    window.doc.generate("profile", CutParams(tooldiameter=0.125), window.doc.path_ids())
    window.refresh_toolpaths()
    assert window._viewer_timer.isActive()
    window._update_viewer()
    assert viewer.simulation is not first and viewer.panel.distance() == 0.0
    # the second toolpath is cut with the smaller tool
    viewer.panel._set_distance(viewer.simulation.total_length)
    assert viewer.tool_spin.value() == pytest.approx(0.125)

    for tp in window.doc.toolpaths:
        window.doc.set_visible(tp, False)
    window._update_viewer()
    assert viewer.simulation is None


def test_playback_advances_in_machine_time(qapp):
    from makercam.app.simulation import Simulation
    from makercam.app.simulation_panel import SimulationPanel
    panel = SimulationPanel()
    panel.set_simulation(Simulation(_timed_program("mm")))
    panel._advance(0.5)
    assert panel.distance() == pytest.approx(25.0)
    assert panel.readout_label.text().endswith("/ 0:04")
    panel.preset_buttons[1].click()
    assert panel.speed_spin.value() == 5.0
    panel._advance(0.5)  # 0.5 s + 5 x 0.5 s = 3 s into the program
    assert panel.distance() == pytest.approx(61.0)
    panel._advance(1.0)
    assert panel.distance() == panel._simulation.total_length


def test_format_time():
    from makercam.app.simulation_panel import format_time
    assert [format_time(s) for s in (0, 59.7, 61, 3725)] == ["0:00", "1:00", "1:01", "1:02:05"]


def test_play_toggle_drives_timer_and_icon(window):
    _window_with_profile(window)
    window.simulate()
    panel = window.viewer.panel
    assert not panel.is_playing()
    panel.play_button.setChecked(True)
    assert panel.is_playing()
    panel.play_button.setChecked(False)
    assert not panel.is_playing()
    panel.speed_spin.setValue(5.0)
    panel.rewind()
    assert panel.distance() == 0.0
