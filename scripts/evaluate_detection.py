"""
Rejoue des vidéos d'exemple à travers le détecteur de mouvement et
compare plusieurs réglages de détection.

Organisation attendue :

    data/samples/
        with_fish/        vidéos contenant au moins un poisson
        without_fish/     vidéos sans poisson (bullage, lumière...)
        annotations.json  (facultatif) moments où le poisson est visible

Format de annotations.json (temps en secondes depuis le début du clip) :

    {
        "clip_001.mp4": [[8.1, 9.0]],
        "clip_002.mp4": [[0.0, 0.6]]
    }

Une vidéo de with_fish sans annotation est considérée comme contenant
un poisson sur toute sa durée.

La logique d'événement reproduit celle de l'application :
- cellule déclenchée si son pourcentage >= seuil ;
- événement confirmé après N images consécutives déclenchées ;
- fin d'événement après un délai sans mouvement.

Exemples :

    python scripts/evaluate_detection.py
    python scripts/evaluate_detection.py --disable-top-rows 1
    python scripts/evaluate_detection.py --sweep --disable-top-rows 1
    python scripts/evaluate_detection.py --preset fond_filtre --export-dir out
"""

import argparse
import itertools
import json
import sys
from dataclasses import dataclass, field, replace
from pathlib import Path

import cv2
import numpy as np

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from motion.motion_detector import MotionDetector  # noqa: E402


@dataclass(frozen=True)
class DetectionSettings:
    name: str
    mode: str = "difference"
    pixel_threshold: int = 25
    background_history: int = 500
    background_threshold: float = 25.0
    min_blob_area: int = 0
    min_blob_solidity: float = 0.0
    object_polarity: str = "any"
    global_change_limit: float = 0.0
    cell_threshold: float = 10.0
    required_motion_frames: int = 3
    no_motion_delay: float = 1.0

    def describe(self):
        parts = [f"mode={self.mode}"]

        if self.mode in ("difference", "combined"):
            parts.append(f"pix={self.pixel_threshold}")

        if self.mode in ("background", "combined"):
            parts.append(
                f"hist={self.background_history} "
                f"var={self.background_threshold:g}"
            )

        parts.append(f"blob>={self.min_blob_area}")

        if self.min_blob_solidity > 0:
            parts.append(f"solid>={self.min_blob_solidity:g}")

        if self.object_polarity != "any":
            parts.append(f"pol={self.object_polarity}")

        if self.global_change_limit > 0:
            parts.append(f"glob<{self.global_change_limit:g}%")

        parts.append(f"cell>={self.cell_threshold:g}%")
        parts.append(f"N={self.required_motion_frames}")

        return " ".join(parts)


PRESETS = {
    "actuel": DetectionSettings(
        name="actuel",
    ),
    "difference_filtre": DetectionSettings(
        name="difference_filtre",
        mode="difference",
        pixel_threshold=25,
        min_blob_area=150,
        global_change_limit=30.0,
        cell_threshold=1.0,
    ),
    "fond": DetectionSettings(
        name="fond",
        mode="background",
        background_history=300,
        background_threshold=25.0,
        cell_threshold=1.0,
    ),
    "fond_filtre": DetectionSettings(
        name="fond_filtre",
        mode="background",
        background_history=300,
        background_threshold=25.0,
        min_blob_area=150,
        global_change_limit=30.0,
        cell_threshold=1.0,
    ),
    "fond_forme": DetectionSettings(
        name="fond_forme",
        mode="background",
        background_history=300,
        background_threshold=25.0,
        min_blob_area=250,
        min_blob_solidity=0.8,
        object_polarity="dark",
        global_change_limit=30.0,
        cell_threshold=1.0,
    ),
    "fond_strict": DetectionSettings(
        name="fond_strict",
        mode="background",
        background_history=300,
        background_threshold=40.0,
        min_blob_area=350,
        min_blob_solidity=0.8,
        object_polarity="dark",
        global_change_limit=30.0,
        cell_threshold=1.0,
    ),
    "difference_forme": DetectionSettings(
        name="difference_forme",
        mode="difference",
        pixel_threshold=25,
        min_blob_area=250,
        min_blob_solidity=0.8,
        object_polarity="dark",
        global_change_limit=30.0,
        cell_threshold=1.0,
    ),
    "combine_filtre": DetectionSettings(
        name="combine_filtre",
        mode="combined",
        pixel_threshold=40,
        background_history=300,
        background_threshold=25.0,
        min_blob_area=150,
        global_change_limit=30.0,
        cell_threshold=1.0,
    ),
}


@dataclass
class Clip:
    path: Path
    has_fish: bool
    fish_windows: list = field(default_factory=list)


@dataclass
class ClipResult:
    clip: Clip
    duration: float
    events: int
    false_events: int
    event_seconds: float
    false_event_seconds: float
    detected: bool | None
    latency: float | None


def load_clips(samples_directory, annotations_path):
    annotations = {}

    if annotations_path.is_file():
        annotations = json.loads(
            annotations_path.read_text(encoding="utf-8")
        )

    clips = []

    for folder, has_fish in (
        ("with_fish", True),
        ("without_fish", False),
    ):
        for path in sorted(
            (samples_directory / folder).glob("*.mp4")
        ):
            windows = annotations.get(path.name, [])
            clips.append(
                Clip(
                    path=path,
                    has_fish=has_fish,
                    fish_windows=[
                        (float(start), float(end))
                        for start, end in windows
                    ],
                )
            )

    return clips


def read_frames(path):
    capture = cv2.VideoCapture(str(path))
    fps = capture.get(cv2.CAP_PROP_FPS) or 25.0
    frames = []

    while True:
        ok, frame = capture.read()

        if not ok:
            break

        frames.append(frame)

    capture.release()

    return frames, fps


def build_detector(settings, grid_rows, grid_cols):
    return MotionDetector(
        grid_rows=grid_rows,
        grid_cols=grid_cols,
        pixel_threshold=settings.pixel_threshold,
        mode=settings.mode,
        background_history=settings.background_history,
        background_threshold=settings.background_threshold,
        min_blob_area=settings.min_blob_area,
        min_blob_solidity=settings.min_blob_solidity,
        object_polarity=settings.object_polarity,
        global_change_limit=settings.global_change_limit,
    )


def evaluate_clip(
    clip,
    frames,
    fps,
    settings,
    grid_rows,
    grid_cols,
    disabled_cells,
    prime_seconds,
    export_path=None,
):
    detector = build_detector(
        settings,
        grid_rows,
        grid_cols,
    )

    # Le fond est appris en continu dans l'application. Ici, on
    # l'initialise avec la fin du clip (supposée sans poisson) pour
    # ne pas apprendre le poisson comme faisant partie du décor.
    if (
        settings.mode in ("background", "combined")
        and prime_seconds > 0
    ):
        prime_count = min(
            len(frames),
            int(round(prime_seconds * fps)),
        )

        for frame in frames[-prime_count:]:
            detector.process_frame(frame)

        # On garde le fond appris, mais pas l'image précédente.
        detector.previous_frame = None

    writer = None

    if export_path is not None:
        height, width = frames[0].shape[:2]
        writer = cv2.VideoWriter(
            str(export_path),
            cv2.VideoWriter_fourcc(*"mp4v"),
            fps,
            (width * 2, height),
        )

    duration = len(frames) / fps
    windows = clip.fish_windows

    if clip.has_fish and not windows:
        windows = [(0.0, duration)]

    def in_fish_window(t, margin=0.0):
        return any(
            start - margin <= t <= end + margin
            for start, end in windows
        )

    motion_frame_count = 0
    event_active = False
    event_is_false = False
    last_motion_time = None
    events = 0
    false_events = 0
    event_frames = 0
    false_event_frames = 0
    triggered_in_window = []

    for index, frame in enumerate(frames):
        current_time = index / fps
        motion_levels = detector.process_frame(frame)

        triggered = [
            cell_id
            for cell_id, level in motion_levels.items()
            if cell_id not in disabled_cells
            and level >= settings.cell_threshold
        ]

        if triggered:
            motion_frame_count += 1
            last_motion_time = current_time

            if (
                not event_active
                and motion_frame_count
                >= settings.required_motion_frames
            ):
                event_active = True
                events += 1

                # Un événement qui démarre hors du passage d'un
                # poisson (1 s de marge) est une fausse alerte.
                event_is_false = not in_fish_window(
                    current_time,
                    margin=1.0,
                )

                if event_is_false:
                    false_events += 1

        else:
            motion_frame_count = 0

            if (
                event_active
                and last_motion_time is not None
                and current_time - last_motion_time
                >= settings.no_motion_delay
            ):
                event_active = False

        if triggered and in_fish_window(current_time):
            triggered_in_window.append(current_time)

        if event_active:
            event_frames += 1

            if event_is_false:
                false_event_frames += 1

        if writer is not None:
            writer.write(
                render_debug_frame(
                    frame,
                    detector.last_mask,
                    motion_levels,
                    triggered,
                    disabled_cells,
                    grid_rows,
                    grid_cols,
                    event_active,
                    current_time,
                )
            )

    if writer is not None:
        writer.release()

    detected = None
    latency = None

    if clip.has_fish:
        # Le poisson est détecté s'il a lui-même produit assez
        # d'images déclenchées pour confirmer un événement.
        detected = (
            len(triggered_in_window)
            >= settings.required_motion_frames
        )

        if detected:
            first_start = min(start for start, _ in windows)
            latency = max(
                0.0,
                triggered_in_window[
                    settings.required_motion_frames - 1
                ]
                - first_start,
            )

    return ClipResult(
        clip=clip,
        duration=duration,
        events=events,
        false_events=false_events,
        event_seconds=event_frames / fps,
        false_event_seconds=false_event_frames / fps,
        detected=detected,
        latency=latency,
    )


def render_debug_frame(
    frame,
    mask,
    motion_levels,
    triggered,
    disabled_cells,
    grid_rows,
    grid_cols,
    event_active,
    current_time,
):
    left = frame.copy()
    height, width = left.shape[:2]

    if mask is None:
        mask = np.zeros((height, width), dtype=np.uint8)

    right = cv2.cvtColor(mask, cv2.COLOR_GRAY2BGR)

    for row in range(grid_rows):
        for col in range(grid_cols):
            cell_id = row * grid_cols + col
            x1 = col * width // grid_cols
            x2 = (col + 1) * width // grid_cols
            y1 = row * height // grid_rows
            y2 = (row + 1) * height // grid_rows

            if cell_id in disabled_cells:
                color = (80, 80, 80)
            elif cell_id in triggered:
                color = (0, 0, 255)
            else:
                color = (0, 120, 0)

            thickness = 2 if cell_id in triggered else 1

            for image in (left, right):
                cv2.rectangle(
                    image,
                    (x1, y1),
                    (x2 - 1, y2 - 1),
                    color,
                    thickness,
                )

            level = motion_levels.get(cell_id, 0.0)

            if level >= 0.5:
                cv2.putText(
                    right,
                    f"{level:.0f}",
                    (x1 + 3, y1 + 14),
                    cv2.FONT_HERSHEY_SIMPLEX,
                    0.4,
                    color,
                    1,
                )

    status = "EVENEMENT" if event_active else ""
    cv2.putText(
        left,
        f"{current_time:6.2f}s {status}",
        (8, 24),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.7,
        (0, 0, 255) if event_active else (0, 255, 0),
        2,
    )

    return np.hstack([left, right])


def summarize(results):
    fish_results = [r for r in results if r.clip.has_fish]

    detected = sum(1 for r in fish_results if r.detected)
    false_events = sum(r.false_events for r in results)
    # Durée sans poisson approximée par la durée totale :
    # les passages de poissons sont courts.
    empty_duration = sum(r.duration for r in results)
    false_seconds = sum(r.false_event_seconds for r in results)

    return {
        "detected": detected,
        "fish_clips": len(fish_results),
        "false_events": false_events,
        "false_ratio": (
            100 * false_seconds / empty_duration
            if empty_duration
            else 0.0
        ),
        "false_per_minute": (
            false_events / (empty_duration / 60)
            if empty_duration
            else 0.0
        ),
    }


def print_details(settings, results):
    print(f"\n=== {settings.name} : {settings.describe()}")

    for r in results:
        label = "poisson" if r.clip.has_fish else "vide   "
        detail = ""

        if r.clip.has_fish:
            if r.detected:
                detail = f"DÉTECTÉ (délai {r.latency:.2f} s)"
            else:
                detail = "MANQUÉ"

        print(
            f"  [{label}] {r.clip.path.name:45s} "
            f"{r.duration:6.1f} s | événements {r.events:3d} "
            f"(dont faux {r.false_events:3d}) | "
            f"en événement {100 * r.event_seconds / r.duration:5.1f} % "
            f"{detail}"
        )

    s = summarize(results)
    print(
        f"  -> poissons détectés {s['detected']}/{s['fish_clips']} | "
        f"fausses alertes {s['false_events']} "
        f"({s['false_per_minute']:.1f}/min, "
        f"{s['false_ratio']:.1f} % du temps sans poisson)"
    )


def sweep_settings(base_name):
    grid = {
        "mode": ["background", "combined"],
        "background_threshold": [25.0, 40.0],
        "min_blob_area": [250, 350],
        "min_blob_solidity": [0.8, 0.88],
        "object_polarity": ["dark"],
        "cell_threshold": [1.0, 3.0],
    }

    keys = list(grid)

    for values in itertools.product(*grid.values()):
        params = dict(zip(keys, values))

        if (
            params["mode"] == "difference"
            and params["background_threshold"] != 25.0
        ):
            continue

        yield replace(
            PRESETS["fond"],
            name=base_name,
            background_history=300,
            pixel_threshold=(
                25 if params["mode"] == "difference" else 40
            ),
            global_change_limit=30.0,
            **params,
        )


def main():
    # Console Windows : forcer l'UTF-8 pour les accents.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(
        description=(
            "Compare des réglages de détection sur des "
            "vidéos d'exemple."
        )
    )
    parser.add_argument(
        "--samples",
        type=Path,
        default=PROJECT_ROOT / "data" / "samples",
    )
    parser.add_argument(
        "--annotations",
        type=Path,
        default=None,
        help="Par défaut : <samples>/annotations.json",
    )
    parser.add_argument(
        "--preset",
        action="append",
        choices=sorted(PRESETS),
        help="Réglage(s) à tester. Par défaut : tous.",
    )
    parser.add_argument("--grid-rows", type=int, default=8)
    parser.add_argument("--grid-cols", type=int, default=8)
    parser.add_argument(
        "--disable-top-rows",
        type=int,
        default=0,
        help="Désactive les N premières lignes (surface de l'eau).",
    )
    parser.add_argument(
        "--prime-seconds",
        type=float,
        default=1.0,
        help=(
            "Secondes de fin de clip utilisées pour apprendre "
            "le fond avant le rejeu."
        ),
    )
    parser.add_argument(
        "--sweep",
        action="store_true",
        help="Teste une grille de paramètres et affiche le classement.",
    )
    parser.add_argument(
        "--export-dir",
        type=Path,
        default=None,
        help=(
            "Écrit une vidéo de diagnostic (image + masque + "
            "grille) par clip et par réglage."
        ),
    )
    args = parser.parse_args()

    annotations_path = (
        args.annotations
        or args.samples / "annotations.json"
    )
    clips = load_clips(args.samples, annotations_path)

    if not clips:
        print(f"Aucune vidéo trouvée dans {args.samples}")
        return 1

    disabled_cells = {
        row * args.grid_cols + col
        for row in range(args.disable_top_rows)
        for col in range(args.grid_cols)
    }

    print("Chargement des vidéos...")
    loaded = []

    for clip in clips:
        frames, fps = read_frames(clip.path)
        loaded.append((clip, frames, fps))
        print(
            f"  {clip.path.name} : {len(frames)} images, "
            f"{fps:.1f} fps, fenêtres poisson "
            f"{clip.fish_windows or ('tout le clip' if clip.has_fish else '-')}"
        )

    def run(settings, export=False):
        results = []

        for clip, frames, fps in loaded:
            export_path = None

            if export and args.export_dir is not None:
                args.export_dir.mkdir(parents=True, exist_ok=True)
                export_path = (
                    args.export_dir
                    / f"{clip.path.stem}__{settings.name}.mp4"
                )

            results.append(
                evaluate_clip(
                    clip,
                    frames,
                    fps,
                    settings,
                    args.grid_rows,
                    args.grid_cols,
                    disabled_cells,
                    args.prime_seconds,
                    export_path,
                )
            )

        return results

    if args.sweep:
        ranking = []
        candidates = list(sweep_settings("sweep"))
        print(f"\nBalayage de {len(candidates)} réglages...")

        for settings in candidates:
            s = summarize(run(settings))
            ranking.append((settings, s))

        # Priorité : détecter tous les poissons, puis le moins
        # de fausses alertes, puis le moins de temps en événement.
        ranking.sort(
            key=lambda item: (
                -item[1]["detected"],
                item[1]["false_events"],
                item[1]["false_ratio"],
            )
        )

        print("\nMeilleurs réglages :")

        for settings, s in ranking[:15]:
            print(
                f"  {s['detected']}/{s['fish_clips']} poissons | "
                f"{s['false_events']:3d} fausses alertes "
                f"({s['false_ratio']:5.1f} % du temps) | "
                f"{settings.describe()}"
            )

        return 0

    for name in args.preset or list(PRESETS):
        settings = PRESETS[name]
        print_details(settings, run(settings, export=True))

    return 0


if __name__ == "__main__":
    sys.exit(main())
