import os

# Not setdefault: a desktop session may export e.g. "xcb", and on a real screen
# the user's mouse and window manager interfere with the tests.
os.environ["QT_QPA_PLATFORM"] = "offscreen"

import pytest

pytest.importorskip("PySide6")


@pytest.fixture(scope="session")
def qapp():
    from PySide6.QtCore import QStandardPaths
    from PySide6.QtWidgets import QApplication
    QStandardPaths.setTestModeEnabled(True)
    app = QApplication.instance() or QApplication([])
    from makercam.app import theme
    theme.apply(app, "dark")
    return app


@pytest.fixture
def qapp_guard(qapp):
    return qapp


@pytest.fixture
def messages(monkeypatch):
    """Record (and never block on) message boxes."""
    from PySide6.QtWidgets import QMessageBox
    log = []

    def rec(kind):
        def f(parent, title, text, *a, **k):
            log.append((kind, title, text))
            return QMessageBox.Discard if kind == "question" else QMessageBox.Ok
        return f

    monkeypatch.setattr(QMessageBox, "warning", staticmethod(rec("warning")))
    monkeypatch.setattr(QMessageBox, "critical", staticmethod(rec("critical")))
    monkeypatch.setattr(QMessageBox, "question", staticmethod(rec("question")))
    return log


@pytest.fixture
def window(qapp, tmp_path, monkeypatch, messages):
    """A MainWindow with the real canvas, an isolated tool library/settings, and
    message boxes recorded.  Its document is in inches, unlike the app's default."""
    from PySide6.QtCore import QSettings
    from makercam.app import main as main_mod
    from makercam.document import Document

    monkeypatch.setenv("MAKERCAM_TOOLS", str(tmp_path / "tools.json"))
    settings = QSettings(str(tmp_path / "settings.ini"), QSettings.IniFormat)
    w = main_mod.MainWindow(doc=Document(unit="in"), settings=settings)
    yield w
    w.doc.modified = False
    w.close()


@pytest.fixture
def accept_dialogs(monkeypatch):
    """Make every modal QDialog.exec() accept immediately (defaults are used)."""
    from PySide6.QtWidgets import QDialog
    monkeypatch.setattr(QDialog, "exec", lambda self: QDialog.Accepted)
