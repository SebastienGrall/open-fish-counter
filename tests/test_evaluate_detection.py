"""
Tests du script d'évaluation hors ligne (scripts/evaluate_detection.py)
sur des clips synthétiques.
"""

import json

import cv2
import numpy as np

from evaluate_detection import (
    PRESETS,
    Clip,
    evaluate_clip,
    load_clips,
    summarize,
)

FPS = 20.0
HEIGHT = 240
WIDTH = 320


def make_clip(seconds, fish_between=None, flicker_between=None):
    """
    Clip synthétique : fond clair stable.
    fish_between : (début, fin) en secondes d'un poisson qui traverse.
    flicker_between : (début, fin) d'un nuage de petites bulles
    claires qui scintillent dans le coin supérieur gauche (bullage).
    """
    rng = np.random.default_rng(0)
    frames = []

    for index in range(int(seconds * FPS)):
        t = index / FPS
        gray = np.clip(
            180 + rng.normal(0, 3, (HEIGHT, WIDTH)),
            0,
            255,
        ).astype(np.uint8)
        frame = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)

        if flicker_between and flicker_between[0] <= t <= flicker_between[1]:
            for _ in range(120):
                x = int(rng.integers(20, 120))
                y = int(rng.integers(20, 100))
                cv2.circle(frame, (x, y), 2, (255, 255, 255), -1)

        if fish_between and fish_between[0] <= t <= fish_between[1]:
            progress = (t - fish_between[0]) / (fish_between[1] - fish_between[0])
            x = int(30 + progress * (WIDTH - 60))
            cv2.ellipse(frame, (x, 150), (22, 8), 0, 0, 360, (40, 40, 40), -1)

        frames.append(frame)

    return frames


def run(clip, frames, preset):
    return evaluate_clip(
        clip,
        frames,
        FPS,
        PRESETS[preset],
        grid_rows=8,
        grid_cols=8,
        disabled_cells=set(),
        prime_seconds=1.0,
    )


def test_fish_detected_inside_annotated_window(tmp_path):
    frames = make_clip(6.0, fish_between=(3.0, 4.5))
    clip = Clip(path=tmp_path / "a.mp4", has_fish=True, fish_windows=[(3.0, 4.5)])

    result = run(clip, frames, "fond_forme")

    assert result.detected
    assert result.latency < 0.5
    assert result.false_events == 0


def test_bubbling_is_a_false_alert_for_current_settings_only(tmp_path):
    frames = make_clip(6.0, flicker_between=(1.0, 5.0))
    clip = Clip(path=tmp_path / "b.mp4", has_fish=False)

    current = run(clip, frames, "actuel")
    filtered = run(clip, frames, "fond_forme")

    # Réglage historique : le scintillement déclenche.
    assert current.false_events >= 1
    # Objets clairs et minuscules : éliminés par les filtres.
    assert filtered.false_events == 0
    assert filtered.detected is None


def test_summarize_counts_detections_and_false_alerts(tmp_path):
    fish = Clip(path=tmp_path / "f.mp4", has_fish=True, fish_windows=[(3.0, 4.5)])
    empty = Clip(path=tmp_path / "e.mp4", has_fish=False)

    results = [
        run(fish, make_clip(6.0, fish_between=(3.0, 4.5)), "fond_forme"),
        run(empty, make_clip(6.0, flicker_between=(1.0, 5.0)), "actuel"),
    ]
    summary = summarize(results)

    assert summary["fish_clips"] == 1
    assert summary["detected"] == 1
    assert summary["false_events"] >= 1
    assert summary["false_ratio"] > 0


def test_load_clips_reads_folders_and_annotations(tmp_path):
    (tmp_path / "with_fish").mkdir()
    (tmp_path / "without_fish").mkdir()
    (tmp_path / "with_fish" / "poisson.mp4").touch()
    (tmp_path / "with_fish" / "sans_annotation.mp4").touch()
    (tmp_path / "without_fish" / "vide.mp4").touch()

    annotations = tmp_path / "annotations.json"
    annotations.write_text(
        json.dumps({"poisson.mp4": [[8.1, 9.0]]}),
        encoding="utf-8",
    )

    clips = {clip.path.name: clip for clip in load_clips(tmp_path, annotations)}

    assert clips["poisson.mp4"].has_fish
    assert clips["poisson.mp4"].fish_windows == [(8.1, 9.0)]
    assert clips["sans_annotation.mp4"].fish_windows == []
    assert not clips["vide.mp4"].has_fish
