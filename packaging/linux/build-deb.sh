#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd -- "${SCRIPT_DIR}/../.." && pwd)"
cd "${PROJECT_ROOT}"

PACKAGE_NAME="open-fish-counter"

# Identité du logiciel : source unique, src/version.py (lu sans
# importer l'application).
read_version_constant() {
    PYTHONIOENCODING=utf-8 python3 - "$1" <<'PY'
import importlib.util
import sys
from pathlib import Path

spec = importlib.util.spec_from_file_location("ofc_version", Path("src/version.py"))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
value = getattr(module, sys.argv[1])
print(", ".join(value) if isinstance(value, tuple) else value)
PY
}

APP_VERSION="$(read_version_constant APP_VERSION)"
APP_DESCRIPTION="$(read_version_constant APP_DESCRIPTION)"
ORGANIZATION_NAME="$(read_version_constant ORGANIZATION_NAME)"
COPYRIGHT="$(read_version_constant COPYRIGHT)"
LICENSE_NAME="$(read_version_constant LICENSE_NAME)"

if [[ -z "${APP_VERSION}" ]]; then
    echo "Erreur: APP_VERSION est vide dans src/version.py." >&2
    exit 1
fi

DEBIAN_VERSION="${APP_VERSION/-alpha/~alpha}"
DEBIAN_VERSION="${DEBIAN_VERSION/-beta/~beta}"
DEBIAN_VERSION="${DEBIAN_VERSION/-rc/~rc}"

ARCHITECTURE="amd64"

PACKAGE_ROOT="${PROJECT_ROOT}/build/deb/${PACKAGE_NAME}_${DEBIAN_VERSION}_${ARCHITECTURE}"
OUTPUT_DIR="${PROJECT_ROOT}/packaging/linux/output"
PYINSTALLER_DIST="${PROJECT_ROOT}/dist/OpenFishCounter"

echo "Application : ${APP_VERSION}"
echo "Version Debian : ${DEBIAN_VERSION}"
echo "Architecture : ${ARCHITECTURE}"

if [[ ! -f "assets/icons/open-fish-counter.svg" ]]; then
    echo "Erreur: assets/icons/open-fish-counter.svg est introuvable." >&2
    exit 1
fi

if [[ ! -f "assets/icons/open-fish-counter-256.png" ]]; then
    echo "Erreur: assets/icons/open-fish-counter-256.png est introuvable." >&2
    exit 1
fi

# Contrôles de l'environnement (venv actif) avant la construction.
if ! python -c "import PyInstaller" >/dev/null 2>&1; then
    echo "Erreur: PyInstaller est absent. Activer le venv puis :" >&2
    echo "  python -m pip install -r requirements-dev.txt" >&2
    exit 1
fi

if ! python -c "import PySide6; PySide6.__version__" >/dev/null 2>&1; then
    echo "Erreur: installation de PySide6 incomplete (PySide6/__init__.py manquant). Reparer avec :" >&2
    echo '  python -m pip install --force-reinstall --no-deps "PySide6_Essentials==6.11.2"' >&2
    exit 1
fi

# Contrôles du projet. SKIP_CHECKS=1 pour les sauter (déconseillé
# pour une livraison).
if [[ "${SKIP_CHECKS:-0}" == "1" ]]; then
    echo "Attention: controles ruff et pytest sautes (SKIP_CHECKS=1)."
elif python -c "import pytest, ruff" >/dev/null 2>&1; then
    python -m ruff format --check .
    python -m ruff check .
    QT_QPA_PLATFORM=offscreen python -m pytest -q
else
    echo "Attention: ruff ou pytest absents, controles sautes" \
        "(python -m pip install -r requirements-dev.txt)."
fi

rm -rf "${PROJECT_ROOT}/build/OpenFishCounter-linux" "${PYINSTALLER_DIST}"

python -m PyInstaller \
    --noconfirm \
    --clean \
    "packaging/linux/OpenFishCounter-linux.spec"

rm -rf "${PACKAGE_ROOT}"
mkdir -p \
    "${PACKAGE_ROOT}/DEBIAN" \
    "${PACKAGE_ROOT}/opt/open-fish-counter" \
    "${PACKAGE_ROOT}/usr/bin" \
    "${PACKAGE_ROOT}/usr/share/applications" \
    "${PACKAGE_ROOT}/usr/share/icons/hicolor/scalable/apps" \
    "${PACKAGE_ROOT}/usr/share/icons/hicolor/256x256/apps" \
    "${PACKAGE_ROOT}/usr/share/doc/${PACKAGE_NAME}" \
    "${OUTPUT_DIR}"

cp -a "${PYINSTALLER_DIST}/." \
    "${PACKAGE_ROOT}/opt/open-fish-counter/"

install -m 0755 /dev/stdin \
    "${PACKAGE_ROOT}/usr/bin/open-fish-counter" <<'LAUNCHER'
#!/usr/bin/env bash
set -e

if [[ -z "${GENICAM_GENTL64_PATH:-}" ]]; then
    DEFAULT_GENTL_PATH="/usr/lib/x86_64-linux-gnu/gentl/tis"

    if [[ -d "${DEFAULT_GENTL_PATH}" ]]; then
        export GENICAM_GENTL64_PATH="${DEFAULT_GENTL_PATH}"
    fi
fi

exec /opt/open-fish-counter/OpenFishCounter "$@"
LAUNCHER

install -m 0644 \
    "packaging/linux/open-fish-counter.desktop" \
    "${PACKAGE_ROOT}/usr/share/applications/open-fish-counter.desktop"

install -m 0644 \
    "assets/icons/open-fish-counter.svg" \
    "${PACKAGE_ROOT}/usr/share/icons/hicolor/scalable/apps/open-fish-counter.svg"

install -m 0644 \
    "assets/icons/open-fish-counter-256.png" \
    "${PACKAGE_ROOT}/usr/share/icons/hicolor/256x256/apps/open-fish-counter.png"

# Licence au format attendu par Debian.
{
    echo "Format: https://www.debian.org/doc/packaging-manuals/copyright-format/1.0/"
    echo "Upstream-Name: Open Fish Counter"
    echo
    echo "Files: *"
    echo "Copyright: ${COPYRIGHT}"
    echo "License: ${LICENSE_NAME}"
    sed -e 's/^$/./' -e 's/^/ /' LICENSE
} > "${PACKAGE_ROOT}/usr/share/doc/${PACKAGE_NAME}/copyright"
chmod 0644 "${PACKAGE_ROOT}/usr/share/doc/${PACKAGE_NAME}/copyright"

cat > "${PACKAGE_ROOT}/DEBIAN/control" <<CONTROL
Package: ${PACKAGE_NAME}
Version: ${APP_VERSION}
Section: science
Priority: optional
Architecture: ${ARCHITECTURE}
Maintainer: ${ORGANIZATION_NAME}
Depends: libc6, libgl1, libglib2.0-0, libx11-6, libx11-xcb1, libxcb1, libxcb-cursor0, libxcb-icccm4, libxcb-image0, libxcb-keysyms1, libxcb-randr0, libxcb-render-util0, libxcb-shape0, libxcb-shm0, libxcb-sync1, libxcb-xfixes0, libxcb-xkb1, libxkbcommon0, libxkbcommon-x11-0, libdbus-1-3, libfontconfig1, libfreetype6
Recommends: desktop-file-utils, hicolor-icon-theme
Description: ${APP_DESCRIPTION}
 Open Fish Counter gere les cameras OpenCV et les cameras industrielles
 The Imaging Source via IC Imaging Control 4. Il detecte le mouvement
 dans une grille de cellules et enregistre des videos des passages.
CONTROL

cat > "${PACKAGE_ROOT}/DEBIAN/postinst" <<'POSTINST'
#!/bin/sh
set -e

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q /usr/share/applications || true
fi

if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true
fi

exit 0
POSTINST
chmod 0755 "${PACKAGE_ROOT}/DEBIAN/postinst"

cat > "${PACKAGE_ROOT}/DEBIAN/postrm" <<'POSTRM'
#!/bin/sh
set -e

if command -v update-desktop-database >/dev/null 2>&1; then
    update-desktop-database -q /usr/share/applications || true
fi

if command -v gtk-update-icon-cache >/dev/null 2>&1; then
    gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true
fi

exit 0
POSTRM
chmod 0755 "${PACKAGE_ROOT}/DEBIAN/postrm"

find "${PACKAGE_ROOT}" -type d -exec chmod 0755 {} +

dpkg-deb --root-owner-group --build \
    "${PACKAGE_ROOT}" \
    "${OUTPUT_DIR}/${PACKAGE_NAME}_${APP_VERSION}_${ARCHITECTURE}.deb"

echo
echo "Paquet cree :"
ls -lh "${OUTPUT_DIR}/${PACKAGE_NAME}_${APP_VERSION}_${ARCHITECTURE}.deb"

echo
echo "Verification du paquet :"
dpkg-deb --info "${OUTPUT_DIR}/${PACKAGE_NAME}_${APP_VERSION}_${ARCHITECTURE}.deb"
