import sys

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from lantopo.assets import ensure_asset_dirs
from lantopo.branding import APP_NAME, ORG_NAME, app_logo_path
from lantopo.diagnostics import install_exception_logging
from lantopo.i18n import load_language
from lantopo.ui.main_window import MainWindow


def main() -> int:
    install_exception_logging()
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName(ORG_NAME)
    load_language()
    ensure_asset_dirs()
    logo = app_logo_path()
    if logo.exists():
        app.setWindowIcon(QIcon(str(logo)))

    window = MainWindow()
    app.aboutToQuit.connect(window.shutdown_workers)
    window.resize(1380, 860)
    window.show()
    result = app.exec()
    window.shutdown_workers()
    return result
