"""3D tool-path view: an orbit camera and an OpenGL widget that draws a
:class:`~makercam.app.simulation.Simulation`.

The whole path is uploaded once; each vertex carries its distance along the
program, and the shader colors it as done or pending by comparing that with the
current distance.  Playback therefore costs the same for any program size.

Only Qt's own OpenGL wrappers are used (no PyOpenGL), with GLSL that runs on
OpenGL 2 / ES 2.
"""

from __future__ import annotations

import math

import numpy as np
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMatrix4x4, QPainter, QSurfaceFormat, QVector4D
from PySide6.QtOpenGL import QOpenGLBuffer, QOpenGLShader, QOpenGLShaderProgram
from PySide6.QtOpenGLWidgets import QOpenGLWidget

from . import theme
from .simulation import Simulation

GL_LINES, GL_TRIANGLES, GL_FLOAT = 0x0001, 0x0004, 0x1406
GL_COLOR_DEPTH_BITS = 0x4000 | 0x0100
GL_DEPTH_TEST, GL_BLEND, GL_CULL_FACE = 0x0B71, 0x0BE2, 0x0B44
GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA = 0x0302, 0x0303

FOV = math.radians(35)
VIEWS = {   # name: (yaw, pitch) of the eye as seen from the target, degrees
    "iso": (-60, 35),
    "top": (-90, 90),
    "front": (-90, 0),
    "right": (0, 0),
}

_PATH_VERTEX = """
attribute vec3 position;
attribute float along;
attribute float rapid;
uniform mat4 mvp;
varying float v_distance;
varying float v_rapid;
void main() {
    v_distance = along;
    v_rapid = rapid;
    gl_Position = mvp * vec4(position, 1.0);
}
"""
_PATH_FRAGMENT = """
varying float v_distance;
varying float v_rapid;
uniform float current;
uniform float dash;
uniform float show_rapids;
uniform vec4 done_color;
uniform vec4 pending_color;
uniform vec4 rapid_color;
void main() {
    bool done = v_distance <= current;
    if (v_rapid > 0.5) {
        if (show_rapids < 0.5 || fract(v_distance / dash) > 0.5) discard;
        gl_FragColor = vec4(rapid_color.rgb, done ? 1.0 : 0.45);
    } else {
        gl_FragColor = done ? done_color : pending_color;
    }
}
"""
_SOLID_VERTEX = """
attribute vec3 position;
attribute float shade;
uniform mat4 mvp;
uniform vec3 offset;
uniform vec3 size;
varying float v_shade;
void main() {
    v_shade = shade;
    gl_Position = mvp * vec4(position * size + offset, 1.0);
}
"""
_SOLID_FRAGMENT = """
varying float v_shade;
uniform vec4 color;
void main() { gl_FragColor = vec4(color.rgb * v_shade, color.a); }
"""


class OrbitCamera:
    """Eye orbiting a target point, Z up.  Angles are in radians."""

    def __init__(self):
        self.target = np.zeros(3)
        self.distance = 10.0
        self.yaw, self.pitch = (math.radians(a) for a in VIEWS["iso"])

    def axes(self) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Unit vectors (right, up, toward the eye); well defined at the poles."""
        cy, sy = math.cos(self.yaw), math.sin(self.yaw)
        cp, sp = math.cos(self.pitch), math.sin(self.pitch)
        return (np.array([-sy, cy, 0.0]), np.array([-sp * cy, -sp * sy, cp]),
                np.array([cp * cy, cp * sy, sp]))

    @property
    def eye(self) -> np.ndarray:
        return self.target + self.axes()[2] * self.distance

    def orbit(self, dx: float, dy: float) -> None:
        self.yaw -= dx * 0.008
        self.pitch = max(-math.pi / 2, min(math.pi / 2, self.pitch + dy * 0.008))

    def units_per_pixel(self, height: float) -> float:
        """Model units covered by one pixel at the target's depth."""
        return 2 * self.distance * math.tan(FOV / 2) / max(1.0, height)

    def pan(self, dx: float, dy: float, height: float) -> None:
        right, up, _ = self.axes()
        self.target = self.target + (up * dy - right * dx) * self.units_per_pixel(height)

    def zoom(self, factor: float, dx: float = 0.0, dy: float = 0.0, height: float = 1.0) -> None:
        """Zoom in by ``factor``, keeping the point (dx, dy) pixels right of and
        below the view center in place."""
        before = self.units_per_pixel(height)
        self.distance /= factor
        shift = before - self.units_per_pixel(height)
        right, up, _ = self.axes()
        self.target = self.target + (right * dx - up * dy) * shift

    def fit(self, center, radius: float, aspect: float) -> None:
        self.target = np.array(center, dtype=float)
        half = math.atan(math.tan(FOV / 2) * min(1.0, aspect))
        self.distance = max(radius, 1e-6) / math.sin(half) * 1.05

    def matrix(self, aspect: float, center, radius: float) -> np.ndarray:
        """4x4 model-to-clip matrix whose depth range holds the given sphere."""
        right, up, back = self.axes()
        eye = self.eye
        view = np.eye(4)
        for row, axis in enumerate((right, up, back)):
            view[row, :3] = axis
            view[row, 3] = -axis @ eye
        depth = float(np.linalg.norm(eye - np.asarray(center)))
        far = depth + radius * 1.1
        near = max(depth - radius * 1.1, min(self.distance, far) * 0.01)
        f = 1 / math.tan(FOV / 2)
        proj = np.zeros((4, 4))
        proj[0, 0] = f / aspect
        proj[1, 1] = f
        proj[2, 2] = (far + near) / (near - far)
        proj[2, 3] = 2 * far * near / (near - far)
        proj[3, 2] = -1
        return proj @ view


def nice_step(size: float) -> float:
    """1/2/5 x 10^n grid spacing giving very roughly 10-20 lines over ``size``."""
    raw = max(size, 1e-6) / 10
    base = 10 ** math.floor(math.log10(raw))
    return max(m * base for m in (1, 2, 5) if m * base <= raw * 1.0001)


def _cylinder(sides: int = 32) -> np.ndarray:
    """Unit cylinder standing on the origin: rows (x, y, z, shade)."""
    rows = []
    for k in range(sides):
        a0, a1 = (2 * math.pi * i / sides for i in (k, k + 1))
        p0, p1 = (math.cos(a0), math.sin(a0)), (math.cos(a1), math.sin(a1))
        s0, s1 = (0.72 + 0.28 * math.cos(a + math.pi / 3) for a in (a0, a1))
        rows += [(*p0, 0, s0), (*p1, 0, s1), (*p1, 1, s1),
                 (*p0, 0, s0), (*p1, 1, s1), (*p0, 1, s0),
                 (0, 0, 1, 1), (*p0, 1, 1), (*p1, 1, 1),
                 (0, 0, 0, 0.5), (*p1, 0, 0.5), (*p0, 0, 0.5)]
    return np.array(rows, dtype=np.float32)


class ToolpathView3D(QOpenGLWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        fmt = QSurfaceFormat()
        fmt.setDepthBufferSize(24)
        fmt.setSamples(4)
        self.setFormat(fmt)
        self.setMinimumSize(240, 180)
        self.camera = OrbitCamera()
        self.gl_error = ""
        self.show_rapids = True
        self._simulation: Simulation | None = None
        self._distance = 0.0
        self._tool_diameter = 0.0
        self._vertices = np.zeros((0, 5), dtype=np.float32)
        self._grid = np.zeros((0, 4), dtype=np.float32)
        self._grid_ranges: dict[str, tuple[int, int]] = {}
        self._axis_tips: dict[str, tuple] = {}
        self._dirty = True
        self._fit_pending = True
        self._last_mouse: QPointF | None = None
        self._path_program = self._solid_program = None
        self._buffers: dict[str, QOpenGLBuffer] = {}
        self._set_bounds()

    # ------------------------------------------------------------ public API
    def set_simulation(self, simulation: Simulation | None, fit: bool = True) -> None:
        self._simulation = simulation
        self._vertices = (simulation.vertices() if simulation is not None
                          else np.zeros((0, 5), dtype=np.float32))
        self._distance = 0.0
        self._set_bounds()
        self._dirty = True
        if fit:
            self.fit()
        self.update()

    def set_distance(self, distance: float) -> None:
        self._distance = distance
        self.update()

    def set_tool_diameter(self, diameter: float) -> None:
        self._tool_diameter = diameter
        self.update()

    def set_show_rapids(self, on: bool) -> None:
        self.show_rapids = on
        self.update()

    def set_view(self, name: str) -> None:
        self.camera.yaw, self.camera.pitch = (math.radians(a) for a in VIEWS[name])
        self.fit()

    def fit(self) -> None:
        # Deferred to the next paint, when the final widget size is known.
        self._fit_pending = True
        self.update()

    def extents(self) -> tuple[np.ndarray, np.ndarray] | None:
        """(min, max) XYZ of the cutting moves (of all moves if none cut)."""
        v = self._vertices
        if not len(v):
            return None
        cut = v[v[:, 4] < 0.5]
        p = (cut if len(cut) else v)[:, :3]
        return p.min(axis=0), p.max(axis=0)

    # -------------------------------------------------------------- geometry
    def _set_bounds(self) -> None:
        if len(self._vertices):
            p = self._vertices[:, :3]
            lo = np.minimum(p.min(axis=0), 0).astype(float)
            hi = np.maximum(p.max(axis=0), 0).astype(float)
        else:
            lo, hi = np.zeros(3), np.array([10.0, 10.0, 0.0])
        self._fit_center = (lo + hi) / 2
        self._fit_radius = max(float(np.linalg.norm(hi - lo)) / 2, 1e-3)

        step = nice_step(float(max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2], 1e-3)))
        x0, y0 = (math.floor(v / step - 1) for v in lo[:2])
        x1, y1 = (math.ceil(v / step + 1) for v in hi[:2])
        groups: dict[str, list] = {"grid_minor": [], "grid_major": []}
        for i in range(x0, x1 + 1):
            groups["grid_major" if i % 5 == 0 else "grid_minor"] += [
                (i * step, y0 * step, 0, 1), (i * step, y1 * step, 0, 1)]
        for i in range(y0, y1 + 1):
            groups["grid_major" if i % 5 == 0 else "grid_minor"] += [
                (x0 * step, i * step, 0, 1), (x1 * step, i * step, 0, 1)]
        self._axis_tips = {"X": (x1 * step, 0, 0), "Y": (0, y1 * step, 0),
                           "Z": (0, 0, max(float(hi[2]), 2 * step))}
        for name, tip in self._axis_tips.items():
            groups[name] = [(0, 0, 0, 1), (*tip, 1)]
        rows: list = []
        self._grid_ranges = {}
        for name, pts in groups.items():
            self._grid_ranges[name] = (len(rows), len(pts))
            rows += pts
        self._grid = np.array(rows, dtype=np.float32)

        g_lo = np.minimum(lo, [x0 * step, y0 * step, 0])
        g_hi = np.maximum(hi, [x1 * step, y1 * step, self._axis_tips["Z"][2]])
        self._scene_center = (g_lo + g_hi) / 2
        self._scene_radius = float(np.linalg.norm(g_hi - g_lo)) / 2

    def _tool_length(self) -> float:
        return max(self._tool_diameter * 5, self._fit_radius * 0.25)

    # ---------------------------------------------------------------- OpenGL
    def initializeGL(self) -> None:  # noqa: N802
        self.gl_error = ""
        self._path_program = self._program(_PATH_VERTEX, _PATH_FRAGMENT)
        self._solid_program = self._program(_SOLID_VERTEX, _SOLID_FRAGMENT)
        self._buffers = {}
        for name in ("path", "grid", "tool"):
            buf = QOpenGLBuffer(QOpenGLBuffer.VertexBuffer)
            buf.create()
            self._buffers[name] = buf
        tool = _cylinder()
        self._tool_vertices = len(tool)
        self._upload("tool", tool)
        self._dirty = True
        self.context().aboutToBeDestroyed.connect(self._release_gl, Qt.DirectConnection)

    def _program(self, vertex: str, fragment: str) -> QOpenGLShaderProgram:
        p = QOpenGLShaderProgram(self)
        if not (p.addShaderFromSourceCode(QOpenGLShader.Vertex, vertex)
                and p.addShaderFromSourceCode(QOpenGLShader.Fragment, fragment) and p.link()):
            self.gl_error = p.log() or "shader error"
        return p

    def _release_gl(self) -> None:
        self.makeCurrent()
        for buf in self._buffers.values():
            buf.destroy()
        self._buffers = {}
        self.doneCurrent()

    def _upload(self, name: str, data: np.ndarray) -> None:
        raw = data.tobytes()
        buf = self._buffers[name]
        buf.bind()
        buf.allocate(raw, len(raw))
        buf.release()

    @staticmethod
    def _color(name: str) -> QVector4D:
        c = theme.qcolor(getattr(theme.current(), name))
        return QVector4D(c.redF(), c.greenF(), c.blueF(), c.alphaF())

    def _bind(self, program, buffer: str, attributes: tuple[tuple[str, int], ...]) -> None:
        program.bind()
        self._buffers[buffer].bind()
        stride = 4 * sum(n for _, n in attributes)
        offset = 0
        for name, n in attributes:
            program.enableAttributeArray(name)
            program.setAttributeBuffer(name, GL_FLOAT, offset, n, stride)
            offset += 4 * n

    def _unbind(self, program, buffer: str, attributes) -> None:
        for name, _ in attributes:
            program.disableAttributeArray(name)
        self._buffers[buffer].release()
        program.release()

    def paintGL(self) -> None:  # noqa: N802
        gl = self.context().functions()
        bg = self._color("canvas_bg")
        gl.glClearColor(bg.x(), bg.y(), bg.z(), 1.0)
        gl.glDepthMask(True)
        gl.glClear(GL_COLOR_DEPTH_BITS)
        if self.gl_error or not self._buffers:
            return
        if self._dirty:
            self._upload("path", self._vertices)
            self._upload("grid", self._grid)
            self._dirty = False
        aspect = self.width() / max(1, self.height())
        if self._fit_pending:
            self.camera.fit(self._fit_center, self._fit_radius, aspect)
            self._fit_pending = False

        matrix = self.camera.matrix(aspect, self._scene_center,
                                    self._scene_radius + self._tool_length())
        mvp = QMatrix4x4(*(float(v) for v in matrix.flatten()))
        dpr = self.devicePixelRatioF()
        gl.glEnable(GL_DEPTH_TEST)
        gl.glEnable(GL_BLEND)
        gl.glDisable(GL_CULL_FACE)
        gl.glBlendFunc(GL_SRC_ALPHA, GL_ONE_MINUS_SRC_ALPHA)

        # Grid and axes never hide the path, even where both lie on Z0.
        solid, solid_attrs = self._solid_program, (("position", 3), ("shade", 1))
        gl.glDepthMask(False)
        self._bind(solid, "grid", solid_attrs)
        solid.setUniformValue("mvp", mvp)
        solid.setUniformValue("offset", 0.0, 0.0, 0.0)
        solid.setUniformValue("size", 1.0, 1.0, 1.0)
        for name, color, width in (("grid_minor", "grid_minor", 1), ("grid_major", "grid_major", 1),
                                   ("X", "axis_x", 2), ("Y", "axis_y", 2), ("Z", "handle", 2)):
            first, count = self._grid_ranges[name]
            solid.setUniformValue("color", self._color(color))
            gl.glLineWidth(width * dpr)
            gl.glDrawArrays(GL_LINES, first, count)
        self._unbind(solid, "grid", solid_attrs)
        gl.glDepthMask(True)

        if len(self._vertices):
            path = self._path_program
            attrs = (("position", 3), ("along", 1), ("rapid", 1))
            self._bind(path, "path", attrs)
            path.setUniformValue("mvp", mvp)
            path.setUniformValue1f("current", self._distance)
            path.setUniformValue1f("dash", self.camera.units_per_pixel(self.height()) * 10)
            path.setUniformValue1f("show_rapids", 1.0 if self.show_rapids else 0.0)
            path.setUniformValue("done_color", self._color("sim_cut"))
            path.setUniformValue("pending_color", self._color("toolpath"))
            path.setUniformValue("rapid_color", self._color("sim_travel"))
            gl.glLineWidth(1.6 * dpr)
            gl.glDrawArrays(GL_LINES, 0, len(self._vertices))
            self._unbind(path, "path", attrs)

        tip = None
        if self._simulation is not None and self._simulation.move_count:
            tip = self._simulation.position_at(self._distance)[:3]
            r = self._tool_diameter / 2
            self._bind(solid, "tool", solid_attrs)
            solid.setUniformValue("mvp", mvp)
            solid.setUniformValue("offset", *(float(v) for v in tip))
            solid.setUniformValue("size", r, r, self._tool_length())
            solid.setUniformValue("color", self._color("accent"))
            gl.glDrawArrays(GL_TRIANGLES, 0, self._tool_vertices)
            self._unbind(solid, "tool", solid_attrs)
        gl.glDisable(GL_DEPTH_TEST)
        self._paint_overlay(matrix, tip)

    def _project(self, matrix: np.ndarray, point) -> QPointF | None:
        c = matrix @ np.array([*point, 1.0])
        if c[3] <= 0:
            return None
        return QPointF((c[0] / c[3] + 1) / 2 * self.width(), (1 - c[1] / c[3]) / 2 * self.height())

    def _paint_overlay(self, matrix: np.ndarray, tip) -> None:
        """Axis letters, and a dot that keeps a small tool visible at any zoom."""
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        t = theme.current()
        for name, point in self._axis_tips.items():
            pos = self._project(matrix, point)
            if pos is not None:
                painter.setPen(theme.qcolor(t.text_dim))
                painter.drawText(pos + QPointF(5, -5), name)
        pos = self._project(matrix, tip) if tip is not None else None
        if pos is not None:
            painter.setPen(theme.qcolor(t.canvas_bg))
            painter.setBrush(theme.qcolor(t.accent))
            painter.drawEllipse(pos, 4, 4)
        painter.end()

    # ----------------------------------------------------------------- mouse
    def mousePressEvent(self, e) -> None:  # noqa: N802
        self._last_mouse = e.position()

    def mouseMoveEvent(self, e) -> None:  # noqa: N802
        if self._last_mouse is None:
            return
        d = e.position() - self._last_mouse
        self._last_mouse = e.position()
        if e.buttons() & Qt.LeftButton and not e.modifiers() & Qt.ShiftModifier:
            self.camera.orbit(d.x(), d.y())
        elif e.buttons():
            self.camera.pan(d.x(), d.y(), self.height())
        self.update()

    def mouseReleaseEvent(self, e) -> None:  # noqa: N802
        if not e.buttons():
            self._last_mouse = None

    def mouseDoubleClickEvent(self, e) -> None:  # noqa: N802
        self.fit()

    def wheelEvent(self, e) -> None:  # noqa: N802
        p = e.position()
        self.camera.zoom(1.0015 ** e.angleDelta().y(), p.x() - self.width() / 2,
                         p.y() - self.height() / 2, self.height())
        self.update()
        e.accept()
