"""
Génère les métadonnées de l'exécutable Windows (onglet « Détails »
des propriétés du fichier) à partir de src/version.py.

Le fichier produit, windows_version_info.txt, est utilisé par
OpenFishCounter.spec et n'est pas versionné.
"""

import ast
import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
VERSION_FILE = PROJECT_ROOT / "src" / "version.py"
OUTPUT_FILE = Path(__file__).resolve().parent / "windows_version_info.txt"


def read_version_constants(path):
    """Constantes littérales de version.py, sans importer l'application."""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    values = {}

    for node in tree.body:
        if not isinstance(node, ast.Assign) or len(node.targets) != 1:
            continue

        target = node.targets[0]

        if not isinstance(target, ast.Name):
            continue

        try:
            values[target.id] = ast.literal_eval(node.value)
        except (ValueError, TypeError):
            continue

    return values


def required_text(values, name):
    value = values.get(name)

    if not isinstance(value, str) or not value.strip():
        raise TypeError(f"La constante {name} est absente ou vide dans {VERSION_FILE}.")

    return value


def version_tuple(version):
    """« 1.1.0 » ou « 1.1.0-beta2 » -> (1, 1, 0, 0) : quatre entiers."""
    numbers = [int(value) for value in re.findall(r"\d+", version.split("-")[0])[:4]]
    numbers.extend([0] * (4 - len(numbers)))
    return tuple(numbers)


def build_content(values):
    app_name = required_text(values, "APP_NAME")
    app_version = required_text(values, "APP_VERSION")
    organization = required_text(values, "ORGANIZATION_NAME")
    description = required_text(values, "APP_DESCRIPTION")
    copyright_text = required_text(values, "COPYRIGHT")
    numbers = ", ".join(str(value) for value in version_tuple(app_version))

    return f"""VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=({numbers}),
    prodvers=({numbers}),
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo([
      StringTable(
        '040C04B0',
        [
          StringStruct('CompanyName', {organization!r}),
          StringStruct('FileDescription', {description!r}),
          StringStruct('FileVersion', {app_version!r}),
          StringStruct('InternalName', 'OpenFishCounter'),
          StringStruct('LegalCopyright', {copyright_text!r}),
          StringStruct('OriginalFilename', 'OpenFishCounter.exe'),
          StringStruct('ProductName', {app_name!r}),
          StringStruct('ProductVersion', {app_version!r})
        ]
      )
    ]),
    VarFileInfo([VarStruct('Translation', [1036, 1200])])
  ]
)
"""


def main():
    content = build_content(read_version_constants(VERSION_FILE))
    OUTPUT_FILE.write_text(content, encoding="utf-8")
    print(OUTPUT_FILE)


if __name__ == "__main__":
    main()
