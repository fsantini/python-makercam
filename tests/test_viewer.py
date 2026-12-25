"""Tests for the 3D G-code viewer window and its camera."""

from __future__ import annotations

import math

import numpy as np
import pytest

GCODE = "G21\nG0 Z5\nG0 X10\nG1 Z-1 F100\nG1 X30 F600\nG2 X30 I-5 J0\nG0 Z5\n"


@pytest.fixture
def viewer(qapp, tmp_path, messages):
    from PySide6.QtCore import QSettings
    from makercam.app.viewer import GcodeViewer
    v = GcodeViewer(QSettings(str(tmp_path / "s.ini"), QSettings.IniFormat), standalone=True)
    yield v
    v.close()


def _pixel(camera, point, width=200, height=100):
    c = camera.matrix(width / height, (0, 0, 0), 20) @ np.array([*point, 1.0])
    return (c[0] / c[3] + 1) / 2 * width, (1 - c[1] / c[3]) / 2 * height


def test_camera_views_have_the_expected_orientation():
    from makercam.app.view3d import VIEWS, OrbitCamera
    cam = OrbitCamera()
    for name, right, up in (("top", (1, 0, 0), (0, 1, 0)), ("front", (1, 0, 0), (0, 0, 1)),
                            ("right", (0, 1, 0), (0, 0, 1))):
        cam.yaw, cam.pitch = (math.radians(a) for a in VIEWS[name])
        r, u, back = cam.axes()
        assert r == pytest.approx(right, abs=1e-9) and u == pytest.approx(up, abs=1e-9)
        assert np.cross(r, u) == pytest.approx(back)


def test_camera_zoom_and_pan_track_the_cursor():
    from makercam.app.view3d import VIEWS, OrbitCamera
    cam = OrbitCamera()
    cam.yaw, cam.pitch = (math.radians(a) for a in VIEWS["top"])
    before = _pixel(cam, (2, 1, 0))
    cam.zoom(1.5, before[0] - 100, before[1] - 50, 100)
    assert _pixel(cam, (2, 1, 0)) == pytest.approx(before)
    cam.pan(7, -4, 100)
    assert _pixel(cam, (2, 1, 0)) == pytest.approx((before[0] + 7, before[1] - 4))


def test_fit_shows_the_whole_sphere():
    from makercam.app.view3d import OrbitCamera
    cam = OrbitCamera()
    for w, h in ((200, 100), (100, 200)):
        cam.fit((0, 0, 0), 10, w / h)
        for axis in cam.axes()[:2]:
            for sign in (1, -1):
                x, y = _pixel(cam, axis * 10 * sign, w, h)
                assert 0 <= x <= w and 0 <= y <= h


def test_open_reload_and_errors(viewer, tmp_path, messages):
    path = tmp_path / "part.nc"
    path.write_text(GCODE)
    assert viewer.open_file(str(path))
    assert "part.nc" in viewer.windowTitle() and viewer.actions["reload"].isEnabled()
    assert viewer.simulation.program.unit == "mm"
    lo, hi = viewer.view.extents()
    assert lo == pytest.approx((10, -5, -1), abs=0.02) and hi[0] == pytest.approx(30)

    path.write_text(GCODE + "G0 X99\n")
    moves = viewer.simulation.move_count
    viewer.reload()
    assert viewer.simulation.move_count == moves + 1

    current = viewer.simulation
    empty = tmp_path / "empty.nc"
    empty.write_text("(nothing)\n")
    assert not viewer.open_file(str(empty))
    assert not viewer.open_file(str(tmp_path / "missing.nc"))
    assert len(messages) == 2 and viewer.simulation is current
    assert viewer.current_file == str(path)


def test_warnings_are_shown(viewer):
    viewer.show_gcode("G1 X5 F100", "x")
    assert "assuming millimetres" in viewer.warning_label.text()
    viewer.show_gcode(GCODE, "x")
    assert viewer.warning_label.text() == ""


def test_file_opened_in_the_simulation_window_is_not_overwritten(window, tmp_path):
    from makercam.cam.params import CutParams
    from makercam.geometry import shapes
    window.doc.add_paths([shapes.rectangle(2, 2)])
    window.doc.generate("profile", CutParams(tooldiameter=0.25), window.doc.path_ids())
    window.refresh_all()
    window.simulate()
    path = tmp_path / "part.nc"
    path.write_text(GCODE)
    window.viewer.open_file(str(path))
    window._update_viewer()
    assert window.viewer.current_file == str(path)
    window.simulate()
    assert window.viewer.current_file is None


def test_rendering_shows_progress(viewer, qapp):
    from makercam.app import theme
    viewer.show_gcode(GCODE, "x")
    viewer.view.set_view("top")
    viewer.show()
    qapp.processEvents()
    if not viewer.view.isValid() or viewer.view.gl_error:
        pytest.skip("no OpenGL")

    def count(name):
        c = theme.qcolor(getattr(theme.current(), name))
        img = viewer.view.grabFramebuffer().convertToFormat(img_format)
        a = np.frombuffer(img.constBits(), np.uint8).reshape(img.height(), -1, 4)[:, :, :3]
        return int((np.abs(a.astype(int) - (c.red(), c.green(), c.blue())).max(axis=2) < 40).sum())

    from PySide6.QtGui import QImage
    img_format = QImage.Format_RGBA8888
    assert count("toolpath") > 50 and count("sim_cut") == 0
    viewer.panel._set_distance(viewer.simulation.total_length)
    assert count("toolpath") == 0 and count("sim_cut") > 50
