"""Toolbars wrap instead of hiding buttons when the window is small."""

import pytest

pytest.importorskip("PySide6")


def _settle(qapp, n=8):
    for _ in range(n):
        qapp.processEvents()


def _offscreen(window):
    bar, pal = window.command_bar, window.tool_palette
    out = []
    for b in bar.buttons() + pal.buttons():
        corner = b.mapTo(window, b.rect().bottomRight())
        if not b.isVisible() or not window.rect().contains(corner):
            out.append(b.text() or b.toolTip())
    return out


@pytest.mark.parametrize("size", [(1400, 860), (900, 600), (620, 420)])
def test_no_button_hidden_at_any_size(window, qapp, size):
    window.show()
    window.resize(*size)
    _settle(qapp)
    assert _offscreen(window) == []
    # the window honours the requested size (side docks scroll, bars wrap)
    assert (window.width(), window.height()) == size


def test_command_bar_wraps_and_palette_adds_columns(window, qapp):
    wide = (2400, 860)      # one row fits with any font
    window.show()
    window.resize(*wide)
    _settle(qapp)
    one_row, one_col = window.command_bar.height(), window.tool_palette.width()
    window.resize(620, 420)
    _settle(qapp)
    assert window.command_bar.height() > one_row * 1.5
    assert window.tool_palette.width() > one_col * 1.5
    window.resize(*wide)
    _settle(qapp)
    assert window.command_bar.height() == one_row
