"""Built-in line-icon set (24×24, stroke based), rendered from inline SVG.

No external assets: every icon is a few SVG primitives drawn with
``currentColor`` and tinted at render time, so the same set works for the dark
and light themes.  Use :func:`icon` to get a ``QIcon`` (normal / active /
disabled states are generated) and :func:`names` to list what exists.
"""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

# Each value is the *inner* SVG markup of a 24×24 icon.
_ICONS: dict[str, str] = {
    # -- tools ---------------------------------------------------------------
    "select": '<path d="M5 3l14 8-6.2 1.6L10 19z"/>',
    "node": '<path d="M4 20C8 8 16 16 20 4"/><rect x="2.5" y="17.5" width="4" height="4" rx=".5"/>'
            '<rect x="17.5" y="2.5" width="4" height="4" rx=".5"/><circle cx="12" cy="12" r="2"/>',
    "pen": '<path d="M12 19l7-7 3 3-7 7z"/><path d="M18 13l-1.5-7.5L2 2l3.5 14.5L13 18z"/>'
           '<path d="M2 2l7.6 7.6"/><circle cx="11" cy="11" r="2"/>',
    "sketch": '<path d="M3 17c3-6 5 2 8-3s4-7 7-4 2 6 3 6"/><path d="M17.5 3.5l3 3L9 18l-4 1 1-4z"/>',
    "pan": '<path d="M18 11V6a2 2 0 0 0-4 0v5"/><path d="M14 10V4a2 2 0 0 0-4 0v6"/>'
           '<path d="M10 10.5V6a2 2 0 0 0-4 0v8"/>'
           '<path d="M18 8a2 2 0 1 1 4 0v6a8 8 0 0 1-8 8h-2c-2.8 0-4.5-.86-5.99-2.34l-3.6-3.6'
           'a2 2 0 0 1 2.83-2.82L7 15"/>',
    "tab": '<path d="M3 17h5v-5h8v5h5"/><path d="M3 21h18"/>',
    # -- view ----------------------------------------------------------------
    "zoom-in": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3M11 8v6M8 11h6"/>',
    "zoom-out": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3M8 11h6"/>',
    "fit": '<path d="M3 8V5a2 2 0 0 1 2-2h3M16 3h3a2 2 0 0 1 2 2v3M21 16v3a2 2 0 0 1-2 2h-3'
           'M8 21H5a2 2 0 0 1-2-2v-3"/><rect x="8" y="8" width="8" height="8" rx="1"/>',
    "grid": '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M3 9h18M3 15h18M9 3v18M15 3v18"/>',
    "magnet": '<path d="M6 15l-4-4 6.75-6.77a7.79 7.79 0 0 1 11 11L13 22l-4-4 6.39-6.36a2.14 2.14 0 0 0-3-3L6 15"/>'
              '<path d="M5 8l4 4M12 15l4 4"/>',
    "eye": '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
    "eye-off": '<path d="M9.9 4.24A10.9 10.9 0 0 1 12 4c6.5 0 10 7 10 7a18 18 0 0 1-2.16 3.19'
               'M6.6 6.6A17.6 17.6 0 0 0 2 12s3.5 7 10 7a9.7 9.7 0 0 0 5.4-1.6"/>'
               '<path d="M3 3l18 18"/><path d="M14.1 14.1a3 3 0 0 1-4.2-4.2"/>',
    "width": '<path d="M3 12h18"/><path d="M3 7c3 0 3 10 6 10s3-10 6-10 3 10 6 10" opacity=".55"/>',
    "image": '<rect x="3" y="3" width="18" height="18" rx="2"/><circle cx="9" cy="9" r="2"/>'
             '<path d="M21 15l-5-5L5 21"/>',
    "theme": '<path d="M12 3a9 9 0 1 0 9 9 7 7 0 0 1-9-9z"/>',
    # -- file / edit ---------------------------------------------------------
    "new": '<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z"/><path d="M14 3v6h6M12 18v-6M9 15h6"/>',
    "open": '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v1"/>'
            '<path d="M3 7v11a2 2 0 0 0 2 2h13l3-9H7l-3 9"/>',
    "import": '<path d="M12 3v12M7 10l5 5 5-5"/><path d="M5 21h14"/>',
    "save": '<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z"/>'
            '<path d="M17 21v-8H7v8M7 3v5h8"/>',
    "export": '<path d="M12 15V3M7 8l5-5 5 5"/><path d="M5 21h14"/>',
    "gcode": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M7 9l3 3-3 3M13 15h4"/>',
    "undo": '<path d="M9 14L4 9l5-5"/><path d="M4 9h10.5a5.5 5.5 0 0 1 0 11H11"/>',
    "redo": '<path d="M15 14l5-5-5-5"/><path d="M20 9H9.5a5.5 5.5 0 0 0 0 11H13"/>',
    "copy": '<rect x="9" y="9" width="12" height="12" rx="2"/><path d="M5 15H4a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h10a1 1 0 0 1 1 1v1"/>',
    "paste": '<rect x="8" y="2" width="8" height="4" rx="1"/>'
             '<path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/>',
    "cut": '<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M20 4L8.1 15.9M14.5 14.5L20 20M8.1 8.1L12 12"/>',
    "duplicate": '<rect x="8" y="8" width="13" height="13" rx="2"/><path d="M4 16V5a1 1 0 0 1 1-1h11M14.5 11v7M11 14.5h7"/>',
    "trash": '<path d="M3 6h18M8 6V4h8v2M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6M10 11v6M14 11v6"/>',
    "scale": '<path d="M21 3l-7 7M21 3h-6M21 3v6"/><rect x="3" y="11" width="10" height="10" rx="1"/>',
    "rotate": '<path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/>',
    "skew": '<path d="M8 4h13l-5 16H3z"/>',
    "mirror": '<path d="M12 3v18" stroke-dasharray="2 2"/><path d="M9 7L3 17h6zM15 7l6 10h-6z"/>',
    "separate": '<rect x="3" y="3" width="8" height="8" rx="1"/><rect x="13" y="13" width="8" height="8" rx="1"/>'
                '<path d="M14 7h4v4M10 17H6v-4"/>',
    "origin": '<path d="M4 20V4M4 20h16"/><circle cx="4" cy="20" r="2"/><rect x="9" y="6" width="9" height="9" rx="1"/>',
    "reverse": '<path d="M7 7h11l-3-3M17 17H6l3 3"/>',
    "settings": '<circle cx="12" cy="12" r="3"/>'
                '<path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3'
                ' 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1'
                'a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1'
                'a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3'
                'H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1'
                'a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1'
                'a1.7 1.7 0 0 0-1.5 1z"/>',
    "edit": '<path d="M12 20h9"/><path d="M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4z"/>',
    "up": '<path d="M12 19V5M5 12l7-7 7 7"/>',
    "down": '<path d="M12 5v14M19 12l-7 7-7-7"/>',
    "refresh": '<path d="M21 12a9 9 0 0 1-15.5 6.2L3 16M3 12A9 9 0 0 1 18.5 5.8L21 8"/><path d="M21 3v5h-5M3 21v-5h5"/>',
    "batch": '<rect x="3" y="4" width="18" height="4" rx="1"/><rect x="3" y="10" width="18" height="4" rx="1"/>'
             '<rect x="3" y="16" width="18" height="4" rx="1"/>',
    "info": '<circle cx="12" cy="12" r="9"/><path d="M12 16v-4M12 8h.01"/>',
    # -- insert shapes ---------------------------------------------------------
    "circle": '<circle cx="12" cy="12" r="8.5"/>',
    "ellipse": '<ellipse cx="12" cy="12" rx="9.5" ry="6"/>',
    "rect": '<rect x="3.5" y="5.5" width="17" height="13"/>',
    "rounded-rect": '<rect x="3.5" y="5.5" width="17" height="13" rx="4"/>',
    "polygon": '<path d="M12 3l8.5 6.2-3.2 10H6.7L3.5 9.2z"/>',
    "star": '<path d="M12 2.5l2.9 6.1 6.6.8-4.9 4.6 1.3 6.5L12 17.3l-5.9 3.2 1.3-6.5L2.5 9.4l6.6-.8z"/>',
    # -- CAM -----------------------------------------------------------------
    "profile": '<rect x="7" y="7" width="10" height="10" rx="1"/><rect x="3.5" y="3.5" width="17" height="17" rx="4" stroke-dasharray="3 2"/>',
    "pocket": '<rect x="3.5" y="3.5" width="17" height="17" rx="2"/><rect x="7" y="7" width="10" height="10" rx="1"/>'
              '<rect x="10.5" y="10.5" width="3" height="3"/>',
    "follow": '<path d="M3 18c4 0 4-12 9-12s5 12 9 12" stroke-dasharray="3 2"/><circle cx="3" cy="18" r="1.5"/>',
    "drill": '<circle cx="12" cy="12" r="7"/><path d="M12 3v4M12 17v4M3 12h4M17 12h4"/><circle cx="12" cy="12" r="1.5"/>',
    "nest": '<rect x="3" y="3" width="18" height="18" rx="2"/><rect x="6" y="6" width="5" height="7"/>'
            '<path d="M13 6h5v4h-5zM6 15h12v3H6zM13 12h5"/>',
    "boundary": '<rect x="3" y="3" width="18" height="18" rx="2" stroke-dasharray="3 2"/><path d="M8 12h8M12 8v8"/>',
    "simulate": '<path d="M6 4l14 8-14 8z"/>',
    "pause": '<rect x="6" y="4" width="4" height="16" rx="1"/><rect x="14" y="4" width="4" height="16" rx="1"/>',
    "stop": '<rect x="5" y="5" width="14" height="14" rx="2"/>',
    "plus": '<path d="M12 5v14M5 12h14"/>',
    "minus": '<path d="M5 12h14"/>',
    "zoom_in": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3M11 8v6M8 11h6"/>',
    "zoom_out": '<circle cx="11" cy="11" r="7"/><path d="M21 21l-4.3-4.3M8 11h6"/>',
    "eye_off": '<path d="M3 3l18 18"/><path d="M10.6 6.1A10 10 0 0 1 12 6c6 0 10 6 10 6a17 17 0 0 1-3.2 3.7M6.6 6.7A17 17 0 0 0 2 12s4 6 10 6a10 10 0 0 0 4.3-1"/>',
    "tools": '<path d="M14.7 6.3a4 4 0 0 0-5 5L3 18l3 3 6.7-6.7a4 4 0 0 0 5-5l-2.4 2.4-2.6-.6-.6-2.6z"/>',
    "more": '<circle cx="5" cy="12" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="19" cy="12" r="1.6"/>',
    "more-vertical": '<circle cx="12" cy="5" r="1.6"/><circle cx="12" cy="12" r="1.6"/><circle cx="12" cy="19" r="1.6"/>',
    "logo": '<path d="M4 20V9l8-5 8 5v11"/><path d="M8 20v-6l4-2.5 4 2.5v6"/><circle cx="12" cy="9.5" r="1"/>',
}


def names() -> list[str]:
    return sorted(_ICONS)


def _svg(name: str, color: str, stroke: float) -> bytes:
    body = _ICONS[name]
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" width="24" height="24" '
        f'fill="none" stroke="{color}" stroke-width="{stroke}" stroke-linecap="round" '
        f'stroke-linejoin="round">{body}</svg>'
    ).encode()


def pixmap(name: str, color: str, size: int = 20, stroke: float = 1.75,
           dpr: float = 2.0) -> QPixmap:
    """Render icon ``name`` tinted ``color`` (any CSS/Qt color) at ``size`` px."""
    renderer = QSvgRenderer(QByteArray(_svg(name, QColor(color).name(), stroke)))
    pm = QPixmap(int(size * dpr), int(size * dpr))
    pm.fill(Qt.transparent)
    painter = QPainter(pm)
    painter.setRenderHint(QPainter.Antialiasing)
    renderer.render(painter, QRectF(0, 0, size * dpr, size * dpr))
    painter.end()
    pm.setDevicePixelRatio(dpr)
    return pm


@lru_cache(maxsize=512)
def _icon(name: str, normal: str, active: str, disabled: str, checked: str, size: int) -> QIcon:
    ic = QIcon()
    ic.addPixmap(pixmap(name, normal, size), QIcon.Normal, QIcon.Off)
    ic.addPixmap(pixmap(name, active, size), QIcon.Active, QIcon.Off)
    ic.addPixmap(pixmap(name, disabled, size), QIcon.Disabled, QIcon.Off)
    ic.addPixmap(pixmap(name, checked, size), QIcon.Normal, QIcon.On)
    ic.addPixmap(pixmap(name, checked, size), QIcon.Active, QIcon.On)
    return ic


def icon(name: str, size: int = 20) -> QIcon:
    """A themed QIcon for ``name`` (colors come from the active theme)."""
    from .theme import current
    t = current()
    if name not in _ICONS:
        name = "info"
    return _icon(name, t.icon, t.text, t.text_disabled, t.accent_text_on_soft, size)
