# -*- mode: python ; coding: utf-8 -*-
#
# Construction Windows (dossier portable « onedir »).
# Lancer via packaging\windows\build-installer.ps1, qui génère
# d'abord windows_version_info.txt à partir de src/version.py.

from pathlib import Path

from PyInstaller.utils.hooks import collect_all

SPEC_DIRECTORY = Path(SPECPATH).resolve()
PROJECT_ROOT = SPEC_DIRECTORY.parent.parent
SOURCE_DIRECTORY = PROJECT_ROOT / "src"
MAIN_SCRIPT = SOURCE_DIRECTORY / "main.py"

ICONS_DIRECTORY = PROJECT_ROOT / "assets" / "icons"
APP_ICON = ICONS_DIRECTORY / "open-fish-counter.ico"
APP_ICON_PNG = ICONS_DIRECTORY / "open-fish-counter-512.png"
LICENSE_FILE = PROJECT_ROOT / "LICENSE"
VERSION_INFO = SPEC_DIRECTORY / "windows_version_info.txt"

if not VERSION_INFO.is_file():
    raise SystemExit(
        f"{VERSION_INFO} est introuvable : lancer d'abord "
        "packaging\\windows\\create_version_info.py (fait par build-installer.ps1)."
    )

datas = [
    (str(APP_ICON_PNG), "assets/icons"),
    # Affichée par « Aide › À propos › Afficher la licence ».
    (str(LICENSE_FILE), "."),
]
binaries = []
hiddenimports = []

for package_name in ("imagingcontrol4", "cv2"):
    package_datas, package_binaries, package_hiddenimports = collect_all(package_name)
    datas += package_datas
    binaries += package_binaries
    hiddenimports += package_hiddenimports

a = Analysis(
    [str(MAIN_SCRIPT)],
    pathex=[str(SOURCE_DIRECTORY)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "pytest", "ruff"],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="OpenFishCounter",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    # UPX désactivé : il peut casser les DLL Qt et déclencher des
    # alertes antivirus.
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(APP_ICON),
    version=str(VERSION_INFO),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="OpenFishCounter",
)
