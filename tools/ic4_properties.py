"""
Affiche les capacités réelles d'une caméra IC4 (exposition, gain,
automatismes, image) : plages, pas, unités, valeurs actuelles.

Lecture seule : aucune propriété n'est modifiée.
La caméra ne doit pas être ouverte par une autre application.

Usage :
    python tools/ic4_properties.py
    python tools/ic4_properties.py --serial 09620071
"""

from __future__ import annotations

import argparse
import sys

import imagingcontrol4 as ic4

PROPERTIES = (
    "ACQUISITION_FRAME_RATE",
    "EXPOSURE_AUTO",
    "EXPOSURE_TIME",
    "EXPOSURE_AUTO_LOWER_LIMIT",
    "EXPOSURE_AUTO_UPPER_LIMIT",
    "EXPOSURE_AUTO_UPPER_LIMIT_AUTO",
    "EXPOSURE_AUTO_REFERENCE",
    "EXPOSURE_AUTO_HIGHLIGHT_REDUCTION",
    "GAIN_AUTO",
    "GAIN",
    "GAIN_AUTO_LOWER_LIMIT",
    "GAIN_AUTO_UPPER_LIMIT",
    "BLACK_LEVEL",
    "GAMMA",
    "PIXEL_FORMAT",
    "AUTO_FUNCTIONS_ROI_ENABLE",
    "AUTO_FUNCTIONS_ROI_PRESET",
)


def describe(prop) -> str:
    kind = type(prop).__name__
    parts = [kind]

    for attribute in ("is_available", "is_readonly", "is_locked"):
        try:
            if getattr(prop, attribute):
                parts.append(attribute.removeprefix("is_"))
        except Exception:
            pass

    for attribute in ("minimum", "maximum", "increment", "unit", "value"):
        try:
            parts.append(f"{attribute}={getattr(prop, attribute)!r}")
        except Exception:
            pass

    try:
        entries = [entry.name for entry in prop.entries]
        parts.append(f"entries={entries}")
    except Exception:
        pass

    return " | ".join(parts)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--serial", default=None)
    args = parser.parse_args()

    ic4.Library.init()

    try:
        devices = ic4.DeviceEnum.devices()

        if args.serial:
            devices = [d for d in devices if d.serial == args.serial]

        if not devices:
            print("Aucune caméra IC4 trouvée.")
            return 1

        device = devices[0]
        print(f"Caméra : {device.model_name} | série {device.serial}\n")

        grabber = ic4.Grabber()
        grabber.device_open(device)

        try:
            property_map = grabber.device_property_map

            for name in PROPERTIES:
                prop_id = getattr(ic4.PropId, name, None)

                if prop_id is None:
                    continue

                try:
                    prop = property_map.find(prop_id)
                    print(f"{name:36s} {describe(prop)}")
                except Exception as error:
                    print(f"{name:36s} absente ({error})")

        finally:
            grabber.device_close()
            # Libère les objets IC4 avant de fermer la bibliothèque.
            del grabber, device, devices

    finally:
        ic4.Library.exit()

    return 0


if __name__ == "__main__":
    sys.exit(main())
