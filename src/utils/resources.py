"""
Accès aux fichiers livrés avec l'application (icônes, licence), en
développement comme dans l'application construite avec PyInstaller.
"""

import sys
from pathlib import Path


def resource_path(relative_path):
    """
    Chemin d'une ressource, relatif à la racine du projet en
    développement, ou au dossier de l'application construite.
    """
    if getattr(sys, "frozen", False):
        base_directory = Path(sys._MEIPASS)
    else:
        base_directory = Path(__file__).resolve().parent.parent.parent

    return base_directory / relative_path
