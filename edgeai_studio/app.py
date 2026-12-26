"""Application entry for EdgeAI Studio."""

from __future__ import annotations

import os
import sys

# Share OpenGL contexts before QApplication (required by QtWebEngine)
os.environ.setdefault("QT_LOGGING_RULES", "*.debug=false;qt.gui.icc=false")

from PyQt6 import QtCore, QtGui, QtWidgets

from edgeai_studio import __appname__, __version__
from edgeai_studio.window import StudioMainWindow


def main() -> None:
    QtCore.QCoreApplication.setAttribute(
        QtCore.Qt.ApplicationAttribute.AA_ShareOpenGLContexts
    )
    app = QtWidgets.QApplication(sys.argv)
    app.setApplicationName(__appname__)
    app.setApplicationVersion(__version__)
    app.setStyle("Fusion")

    palette = QtGui.QPalette()
    palette.setColor(QtGui.QPalette.ColorRole.Window, QtGui.QColor("#0B0F17"))
    palette.setColor(QtGui.QPalette.ColorRole.WindowText, QtGui.QColor("#e2e8f0"))
    palette.setColor(QtGui.QPalette.ColorRole.Base, QtGui.QColor("#111827"))
    palette.setColor(QtGui.QPalette.ColorRole.Text, QtGui.QColor("#e2e8f0"))
    app.setPalette(palette)

    win = StudioMainWindow()
    win.showMaximized()
    win.raise_()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
