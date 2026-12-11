import sys
from pathlib import Path

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from ui.main_window import MainWindow
from utils.resources import resource_path
from version import APP_NAME, APP_VERSION, ORGANIZATION_NAME


def main():
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName(ORGANIZATION_NAME)

    app_icon_path = resource_path(Path("assets") / "icons" / "open-fish-counter-512.png")

    if app_icon_path.is_file():
        app.setWindowIcon(QIcon(str(app_icon_path)))

    window = MainWindow()
    window.show()

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
