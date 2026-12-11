"""
Tests du détecteur de mouvement sur des images synthétiques :
fond clair légèrement bruité, « poisson » = ellipse sombre.
"""

import cv2
import numpy as np
import pytest

from motion.motion_detector import (
    DEFAULT_DETECTOR_SETTINGS,
    MotionDetector,
    normalize_detection_mode,
    normalize_object_polarity,
)

HEIGHT = 240
WIDTH = 320


def make_background(seed=0, level=180, noise=3):
    rng = np.random.default_rng(seed)
    gray = np.clip(
        level + rng.normal(0, noise, (HEIGHT, WIDTH)),
        0,
        255,
    ).astype(np.uint8)
    return cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR)


def draw_fish(frame, center, axes=(22, 8), color=40):
    frame = frame.copy()
    cv2.ellipse(frame, center, axes, 0, 0, 360, (color,) * 3, -1)
    return frame


def cell_of(point, rows=8, cols=8):
    x, y = point
    return (y * rows // HEIGHT) * cols + (x * cols // WIDTH)


def warm_up(detector, frames=60):
    for index in range(frames):
        detector.process_frame(make_background(seed=index))


def reference_levels(previous, current, rows=8, cols=8, pixel_threshold=25):
    """Algorithme du détecteur historique (avant les modes et filtres)."""
    gray_previous = cv2.GaussianBlur(cv2.cvtColor(previous, cv2.COLOR_BGR2GRAY), (5, 5), 0)
    gray_current = cv2.GaussianBlur(cv2.cvtColor(current, cv2.COLOR_BGR2GRAY), (5, 5), 0)
    _, mask = cv2.threshold(
        cv2.absdiff(gray_previous, gray_current),
        pixel_threshold,
        255,
        cv2.THRESH_BINARY,
    )
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))

    height, width = mask.shape
    levels = {}

    for row in range(rows):
        for col in range(cols):
            cell = mask[
                row * height // rows : (row + 1) * height // rows,
                col * width // cols : (col + 1) * width // cols,
            ]
            levels[row * cols + col] = cv2.countNonZero(cell) / cell.size * 100

    return levels


# ----------------------------------------------------------------
# Mode historique
# ----------------------------------------------------------------


def test_first_frame_returns_no_levels():
    detector = MotionDetector()
    assert detector.process_frame(make_background()) == {}


@pytest.mark.parametrize("grid", [(8, 8), (7, 9), (3, 5)])
def test_difference_mode_matches_historical_detector(grid):
    rows, cols = grid
    detector = MotionDetector(grid_rows=rows, grid_cols=cols)
    rng = np.random.default_rng(42)

    previous = None

    for index in range(15):
        frame = make_background(seed=index, noise=12)
        center = (
            int(rng.integers(30, WIDTH - 30)),
            int(rng.integers(30, HEIGHT - 30)),
        )
        frame = draw_fish(frame, center)

        levels = detector.process_frame(frame)

        if previous is not None:
            expected = reference_levels(previous, frame, rows, cols)
            assert levels.keys() == expected.keys()

            for cell_id, value in expected.items():
                assert levels[cell_id] == pytest.approx(value)

        previous = frame


def cells_under_fish(center, axes=(22, 8)):
    """Cellules touchées par le rectangle englobant du poisson."""
    x, y = center
    return {
        cell_of((px, py))
        for px in range(x - axes[0], x + axes[0] + 1)
        for py in range(y - axes[1], y + axes[1] + 1)
    }


def test_moving_fish_triggers_only_cells_it_covers():
    detector = MotionDetector()
    detector.process_frame(draw_fish(make_background(seed=1), (60, 60)))
    levels = detector.process_frame(draw_fish(make_background(seed=1), (220, 170)))

    active = {cell_id for cell_id, value in levels.items() if value > 0}
    expected = cells_under_fish((60, 60)) | cells_under_fish((220, 170))

    assert cell_of((220, 170)) in active
    assert cell_of((60, 60)) in active  # la place quittée change aussi
    assert active <= expected


# ----------------------------------------------------------------
# Image de fond
# ----------------------------------------------------------------


def test_background_mode_detects_still_fish():
    """Un poisson immobile reste détecté, contrairement à la différence."""
    fish_position = (160, 120)

    background = MotionDetector(mode="background")
    difference = MotionDetector(mode="difference")

    for detector in (background, difference):
        warm_up(detector)

    for index in range(3):
        frame = draw_fish(make_background(seed=100 + index), fish_position)
        background_levels = background.process_frame(frame)
        difference_levels = difference.process_frame(frame)

    cell = cell_of(fish_position)

    assert background_levels[cell] > 5
    assert difference_levels[cell] == pytest.approx(0.0)


def test_learning_background_flag():
    detector = MotionDetector(mode="background", background_history=20)
    assert detector.is_learning_background()

    warm_up(detector, frames=20)
    assert not detector.is_learning_background()

    detector.reset()
    assert detector.is_learning_background()

    assert not MotionDetector(mode="difference").is_learning_background()


# ----------------------------------------------------------------
# Filtres
# ----------------------------------------------------------------


def test_dark_polarity_ignores_bright_objects():
    detector = MotionDetector(mode="background", object_polarity="dark")
    warm_up(detector)

    bright = draw_fish(make_background(seed=200), (80, 80), color=255)
    dark = draw_fish(bright, (240, 160), color=30)

    levels = detector.process_frame(dark)

    assert levels[cell_of((80, 80))] == pytest.approx(0.0)
    assert levels[cell_of((240, 160))] > 5


def test_min_blob_area_removes_small_objects():
    detector = MotionDetector(mode="background", min_blob_area=150)
    warm_up(detector)

    frame = make_background(seed=300)
    # Particule : environ 30 px. Poisson : environ 550 px.
    cv2.circle(frame, (60, 60), 3, (30, 30, 30), -1)
    frame = draw_fish(frame, (240, 160))

    levels = detector.process_frame(frame)

    assert levels[cell_of((60, 60))] == pytest.approx(0.0)
    assert levels[cell_of((240, 160))] > 5


def test_min_blob_solidity_removes_irregular_shapes():
    detector = MotionDetector(
        mode="background",
        min_blob_area=50,
        min_blob_solidity=0.8,
    )
    warm_up(detector)

    frame = make_background(seed=400)
    # Forme en croix fine (compacité faible), comme un panache découpé.
    cv2.line(frame, (30, 60), (110, 60), (30, 30, 30), 4)
    cv2.line(frame, (70, 20), (70, 100), (30, 30, 30), 4)
    frame = draw_fish(frame, (240, 160))

    levels = detector.process_frame(frame)

    assert levels[cell_of((70, 60))] == pytest.approx(0.0)
    assert levels[cell_of((240, 160))] > 5


def test_global_change_limit_ignores_lighting_change():
    detector = MotionDetector(mode="background", global_change_limit=30)
    warm_up(detector)

    darker = make_background(seed=500, level=110)
    levels = detector.process_frame(darker)

    assert detector.last_frame_rejected
    assert all(value == 0 for value in levels.values())


def test_stats_are_collected_on_demand():
    detector = MotionDetector(mode="background", min_blob_area=150)
    warm_up(detector)

    frame = draw_fish(make_background(seed=600), (160, 120))

    detector.process_frame(frame)
    assert detector.last_stats["blob_count"] == 0
    assert detector.last_raw_mask is None

    detector.collect_stats = True
    detector.process_frame(frame)
    stats = detector.last_stats

    assert stats["blob_count"] >= 1
    assert stats["kept_count"] >= 1
    assert stats["largest_area"] > 150
    assert stats["largest_kept"]
    assert 0.8 < stats["largest_solidity"] <= 1.0
    assert detector.last_raw_mask is not None


# ----------------------------------------------------------------
# Réglages
# ----------------------------------------------------------------


def test_default_settings():
    assert MotionDetector().get_settings() == DEFAULT_DETECTOR_SETTINGS


def test_apply_settings_normalizes_and_clamps():
    detector = MotionDetector()
    detector.apply_settings(
        {
            "mode": " Background ",
            "object_polarity": "inconnu",
            "pixel_threshold": 999,
            "min_blob_solidity": 3,
            "global_change_limit": -5,
            "min_blob_area": -10,
            "clé_inconnue": 1,
        }
    )
    settings = detector.get_settings()

    assert settings["mode"] == "background"
    assert settings["object_polarity"] == "any"
    assert settings["pixel_threshold"] == 255
    assert settings["min_blob_solidity"] == 1.0
    assert settings["global_change_limit"] == 0.0
    assert settings["min_blob_area"] == 0
    assert "clé_inconnue" not in settings


def test_background_reset_only_when_background_settings_change():
    detector = MotionDetector(mode="background")
    warm_up(detector, frames=5)
    subtractor = detector.background_subtractor

    detector.apply_settings({"min_blob_area": 100, "object_polarity": "dark"})
    assert detector.background_subtractor is subtractor

    detector.apply_settings({"background_threshold": 40})
    assert detector.background_subtractor is None
    assert detector.processed_frames == 0


def test_normalizers():
    assert normalize_detection_mode("COMBINED") == "combined"
    assert normalize_detection_mode(None) == "difference"
    assert normalize_object_polarity("Dark") == "dark"
    assert normalize_object_polarity("") == "any"
