"""
Fenêtre « À propos » : identité du logiciel, environnement technique,
caméra en cours et emplacement des fichiers, avec copie des
informations (utile pour signaler un problème) et affichage de la
licence.
"""

import platform
from importlib import metadata
from pathlib import Path

import cv2
import numpy as np
from PySide6.QtCore import Qt, qVersion
from PySide6.QtGui import QGuiApplication, QPixmap
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QTextEdit,
    QVBoxLayout,
)

from ui.theme import TEXT_MUTED
from utils.resources import resource_path
from version import (
    APP_DESCRIPTION,
    APP_NAME,
    APP_VERSION,
    COPYRIGHT,
    DEVELOPERS,
    LICENSE_NAME,
    ORGANIZATION_NAME,
)

LOGO_PATH = Path("assets") / "icons" / "open-fish-counter-512.png"
LICENSE_PATH = Path("LICENSE")

BACKEND_LABELS = {
    "ic4": "The Imaging Source (IC4)",
    "opencv": "Webcam / caméra OpenCV",
}


def ic4_version():
    """Version d'imagingcontrol4, ou None s'il n'est pas installé."""
    try:
        return metadata.version("imagingcontrol4")
    except metadata.PackageNotFoundError:
        pass

    try:
        import imagingcontrol4
    except ImportError:
        return None

    return getattr(imagingcontrol4, "__version__", "installé")


def pyside_version():
    """
    Version de PySide6. Ne passe pas par PySide6.__version__ : il
    manque si le fichier PySide6/__init__.py a été supprimé (par
    exemple en désinstallant un module complémentaire avec pip), alors
    que le reste de PySide6 fonctionne.
    """
    for distribution in ("PySide6", "PySide6_Essentials", "PySide6-Essentials"):
        try:
            return metadata.version(distribution)
        except metadata.PackageNotFoundError:
            continue

    return f"Qt {qVersion()}"


def operating_system():
    system = platform.system()

    if system == "Windows":
        # platform.release() renvoie « 10 » sous Windows 11.
        build = int(platform.version().split(".")[-1] or 0)
        release = "11" if platform.release() == "10" and build >= 22000 else platform.release()
        return f"Windows {release}"

    return f"{system} {platform.release()}"


def build_about_text(camera=None, files=None):
    """
    Texte des informations techniques.

    camera : backend, model, serial, width, height, fps, is_open ;
    files : configuration, recordings, logs.
    """
    lines = [
        "LOGICIEL",
        f"Nom : {APP_NAME}",
        f"Version : {APP_VERSION}",
        f"Description : {APP_DESCRIPTION}",
        f"Organisme : {ORGANIZATION_NAME}",
        f"Développement : {', '.join(DEVELOPERS)}",
        f"Copyright : {COPYRIGHT}",
        f"Licence : {LICENSE_NAME}",
        "",
        "ENVIRONNEMENT",
        f"Python : {platform.python_version()}",
        f"PySide6 : {pyside_version()}",
        f"OpenCV : {cv2.__version__}",
        f"NumPy : {np.__version__}",
        f"IC Imaging Control 4 : {ic4_version() or 'non installé'}",
        f"Système : {operating_system()}",
        "",
        "CAMÉRA",
    ]

    if camera:
        backend = camera.get("backend")
        lines.append(f"Type : {BACKEND_LABELS.get(backend, backend)}")

        if camera.get("model") or camera.get("serial"):
            lines.append(
                f"Modèle : {camera.get('model') or 'inconnu'}"
                f" (série {camera.get('serial') or 'inconnue'})"
            )

        if camera.get("is_open"):
            lines.append(f"Résolution : {camera.get('width')} × {camera.get('height')} px")
            lines.append(f"Fréquence : {camera.get('fps') or 0:.1f} FPS")
        else:
            lines.append("État : caméra non disponible")
    else:
        lines.append("Aucune caméra configurée.")

    if files:
        lines.extend(
            [
                "",
                "FICHIERS",
                f"Configuration : {files.get('configuration')}",
                f"Enregistrements : {files.get('recordings')}",
                f"Journaux : {files.get('logs')}",
            ]
        )

    return "\n".join(lines)


class AboutDialog(QDialog):
    def __init__(self, camera=None, files=None, parent=None):
        super().__init__(parent)

        self.setWindowTitle(f"À propos de {APP_NAME}")
        self.resize(650, 680)

        self.text = build_about_text(camera, files)

        logo_label = QLabel()
        logo = QPixmap(str(resource_path(LOGO_PATH)))

        if not logo.isNull():
            logo_label.setPixmap(
                logo.scaled(
                    128,
                    128,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )

        logo_label.setAlignment(Qt.AlignmentFlag.AlignCenter)

        title = QLabel(APP_NAME)
        title.setStyleSheet("font-size: 22px; font-weight: 700;")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)

        version_label = QLabel(f"Version {APP_VERSION}")
        version_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        version_label.setStyleSheet(f"color: {TEXT_MUTED};")

        credits = QLabel(
            f"<b>{APP_DESCRIPTION}</b>"
            "<br><br>"
            f"{ORGANIZATION_NAME}<br>"
            f"Développement : {', '.join(DEVELOPERS)}<br>"
            f"{COPYRIGHT}<br>"
            f"Licence : {LICENSE_NAME}"
        )
        credits.setAlignment(Qt.AlignmentFlag.AlignCenter)
        credits.setWordWrap(True)
        credits.setTextFormat(Qt.TextFormat.RichText)

        details = QTextEdit()
        details.setReadOnly(True)
        details.setPlainText(self.text)
        details.setMinimumHeight(230)

        copy_button = QPushButton("Copier les informations")
        copy_button.clicked.connect(self.copy_information)
        license_button = QPushButton("Afficher la licence…")
        license_button.clicked.connect(self.show_license)

        actions_layout = QHBoxLayout()
        actions_layout.addWidget(copy_button)
        actions_layout.addWidget(license_button)
        actions_layout.addStretch()

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(10)
        layout.addWidget(logo_label)
        layout.addWidget(title)
        layout.addWidget(version_label)
        layout.addWidget(credits)
        layout.addSpacing(8)
        layout.addWidget(details, 1)
        layout.addLayout(actions_layout)
        layout.addWidget(buttons)

    def copy_information(self):
        QGuiApplication.clipboard().setText(self.text)
        QMessageBox.information(
            self,
            "Informations copiées",
            "Les informations ont été copiées dans le presse-papiers.",
        )

    def show_license(self):
        license_path = resource_path(LICENSE_PATH)

        try:
            license_text = license_path.read_text(encoding="utf-8")
        except OSError as error:
            QMessageBox.warning(
                self,
                "Licence indisponible",
                f"Le fichier de licence est introuvable :\n\n{license_path}\n\n{error}",
            )
            return

        dialog = QDialog(self)
        dialog.setWindowTitle("Licence du logiciel")
        dialog.resize(820, 650)

        text = QTextEdit()
        text.setReadOnly(True)
        text.setPlainText(license_text)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dialog.reject)

        layout = QVBoxLayout(dialog)
        layout.addWidget(text, 1)
        layout.addWidget(buttons)

        dialog.exec()
