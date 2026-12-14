"""
Enregistrement des paramètres de détection et de la trace image par
image (JSON motion_trace), calée sur les images de la vidéo.
"""

import json
from datetime import datetime, timedelta, timezone

import cv2
import numpy as np
import pytest

from analysis.live_model import LiveModel, run_live_models
from motion.motion_detector import MotionDetector
from recording.frame_buffer import FrameBuffer
from recording.video_recorder import MOTION_BLOB_FIELDS, VideoRecorder

START = datetime(2026, 12, 14, 10, 0, 0, tzinfo=timezone(timedelta(hours=1)))
CONTEXT = {
    "software": {"name": "Open Fish Counter", "version": "9.9.9"},
    "detection_settings": {"pixel_threshold": 25, "active_cells": [0, 1]},
    "camera_settings": {"backend": "opencv"},
    "live_models": [],
}

# Champs exigés par le validateur du Reader (schéma 1).
READER_REQUIRED_FIELDS = {
    "schema_version",
    "record_type",
    "event_id",
    "station_name",
    "video_file",
    "part_number",
    "event_start_time",
    "event_detection_time",
    "video_start_time",
    "video_end_time",
    "frame_count",
    "recording_fps",
    "frame_width",
    "frame_height",
}


def frame(value=0):
    return np.full((48, 64, 3), value, dtype=np.uint8)


def record(index, triggered=()):
    return {
        "max_motion_percent": float(index),
        "triggered_cells": list(triggered),
        "blob_count": 1,
        "blobs": [[index, 0, 2, 2, 4, index + 0.5, 1.0]],
    }


def record_event(tmp_path, pre_records, live_records, max_seconds=600.0, fps=10.0):
    recorder = VideoRecorder(tmp_path, fps=fps, max_video_duration_seconds=max_seconds)

    assert recorder.start(
        pre_event_frames=[frame(i) for i in range(len(pre_records))],
        video_start_time=START,
        fps=fps,
        station_name="Station Test",
        pre_event_records=pre_records,
        event_context=CONTEXT,
    )

    for live_record in live_records:
        assert recorder.write_frame(frame(), live_record)

    recorder.stop()

    videos = tmp_path / "Station_Test" / "2026-12-14" / "videos"
    parts = sorted(videos.glob("*_part*.json"))
    metadata = [
        json.loads(path.read_text(encoding="utf-8")) for path in parts if ".motion" not in path.name
    ]
    traces = [
        json.loads(path.read_text(encoding="utf-8")) for path in parts if ".motion" in path.name
    ]

    return videos, metadata, traces


def test_trace_is_aligned_on_video_frames(tmp_path):
    pre = [record(0), None, record(2, triggered=[1])]
    live = [record(3, triggered=[1, 5]), record(4)]

    videos, metadata, traces = record_event(tmp_path, pre, live)

    assert len(metadata) == 1
    assert len(traces) == 1

    trace = traces[0]
    assert trace["record_type"] == "motion_trace"
    assert trace["video_file"] == metadata[0]["video_file"]
    assert trace["frame_count"] == metadata[0]["frame_count"] == 5
    assert trace["blob_fields"] == list(MOTION_BLOB_FIELDS)

    # Une entrée par image, dans l'ordre du MP4.
    assert [entry["frame_index"] for entry in trace["frames"]] == [0, 1, 2, 3, 4]
    assert [entry.get("max_motion_percent") for entry in trace["frames"]] == [
        0.0,
        None,
        2.0,
        3.0,
        4.0,
    ]

    # La dernière image du pré-buffer est celle du déclenchement.
    assert trace["trigger_frame_index"] == 2
    assert metadata[0]["trigger_frame_index"] == 2

    # Le MP4 contient bien autant d'images que la trace.
    capture = cv2.VideoCapture(str(videos / metadata[0]["video_file"]))
    assert int(capture.get(cv2.CAP_PROP_FRAME_COUNT)) == 5
    capture.release()


def test_metadata_keeps_reader_schema_and_adds_context(tmp_path):
    _, metadata, _ = record_event(tmp_path, [record(0, triggered=[2])], [record(1, triggered=[3])])

    part = metadata[0]

    # Le Reader actuel lit toujours ce JSON : schéma 1, champs requis.
    assert part["schema_version"] == 1
    assert part["record_type"] == "video_part"
    assert part.keys() >= READER_REQUIRED_FIELDS

    assert part["software"] == CONTEXT["software"]
    assert part["detection_settings"] == CONTEXT["detection_settings"]
    assert part["camera_settings"] == CONTEXT["camera_settings"]
    assert part["live_models"] == []
    assert part["motion_trace_file"] == part["video_file"].replace(".mp4", ".motion.json")
    assert part["first_event_frame_index"] == 0
    assert part["detection_summary"] == {
        "frames_with_trace": 2,
        "frames_with_triggered_cells": 2,
        "max_motion_percent": 1.0,
        "triggered_cells": [2, 3],
    }


def test_trace_follows_part_rotation(tmp_path):
    # 1 s à 2 images/s : 2 images par partie.
    pre = [record(0), record(1), record(2)]
    live = [record(3), record(4)]

    _, metadata, traces = record_event(tmp_path, pre, live, max_seconds=1.0, fps=2.0)

    assert [part["frame_count"] for part in metadata] == [2, 2, 1]
    assert [part["first_event_frame_index"] for part in metadata] == [0, 2, 4]

    # Déclenchement sur l'image 2 de l'événement : partie 2, image 0.
    assert [part["trigger_frame_index"] for part in metadata] == [None, 0, None]

    for part, trace in zip(metadata, traces, strict=True):
        assert trace["video_file"] == part["video_file"]
        assert len(trace["frames"]) == part["frame_count"]

    event_indexes = [entry["event_frame_index"] for trace in traces for entry in trace["frames"]]
    blob_x = [entry["blobs"][0][0] for trace in traces for entry in trace["frames"]]
    assert event_indexes == [0, 1, 2, 3, 4]
    assert blob_x == [0, 1, 2, 3, 4]


def test_no_trace_without_records(tmp_path):
    videos, metadata, traces = record_event(tmp_path, [None, None], [None])

    assert traces == []
    assert metadata[0]["motion_trace_file"] is None
    assert metadata[0]["detection_summary"] is None
    assert not list(videos.glob("*.tmp"))


def test_frame_buffer_keeps_record_with_its_frame():
    buffer = FrameBuffer(duration_seconds=10)

    buffer.add_frame(frame(1))
    buffer.set_last_record({"n": 1})
    buffer.add_frame(frame(2))
    buffer.add_frame(frame(3))
    buffer.set_last_record({"n": 3})

    assert buffer.get_records() == [{"n": 1}, None, {"n": 3}]
    assert buffer.get_last_record() == {"n": 3}
    assert [entry["record"] for entry in buffer.get_entries()] == buffer.get_records()
    assert len(buffer.get_frames()) == 3


def test_extract_blobs_returns_moving_zones_sorted_by_area():
    detector = MotionDetector(grid_rows=2, grid_cols=2, pixel_threshold=20)

    background = np.zeros((100, 120, 3), dtype=np.uint8)
    moved = background.copy()
    moved[10:30, 20:60] = 255  # grande zone : 40 x 20
    moved[70:80, 90:100] = 255  # petite zone : 10 x 10

    detector.process_frame(background)
    detector.process_frame(moved)

    count, blobs = detector.extract_blobs()

    assert count == 2

    # Le flou précédant la détection élargit les zones d'un pixel.
    def contains(blob, x, y, width, height):
        bx, by, bw, bh = blob[:4]
        return (
            x - 2 <= bx <= x
            and y - 2 <= by <= y
            and x + width <= bx + bw <= x + width + 2
            and y + height <= by + bh <= y + height + 2
        )

    assert contains(blobs[0], 20, 10, 40, 20)
    assert contains(blobs[1], 90, 70, 10, 10)
    assert blobs[0][4] > blobs[1][4]
    assert blobs[0][5:] == [pytest.approx(39.5, abs=0.5), pytest.approx(19.5, abs=0.5)]

    assert detector.extract_blobs(max_count=1) == (2, blobs[:1])


def test_extract_blobs_without_motion():
    detector = MotionDetector(grid_rows=2, grid_cols=2)

    assert detector.extract_blobs() == (0, [])

    detector.process_frame(frame())
    detector.process_frame(frame())

    assert detector.extract_blobs() == (0, [])


class ConstantModel(LiveModel):
    name = "test"
    version = "1"

    def analyze(self, image, frame_record):
        return {"label": "poisson", "score": 0.9}


class BrokenModel(LiveModel):
    name = "casse"

    def analyze(self, image, frame_record):
        raise RuntimeError("panne")


def test_live_models_outputs_go_into_record():
    result = run_live_models([ConstantModel(), BrokenModel()], frame(), {"blobs": []})

    assert result["model_outputs"] == {"test": {"label": "poisson", "score": 0.9}}
    assert ConstantModel().describe() == {"name": "test", "version": "1"}

    assert "model_outputs" not in run_live_models([BrokenModel()], frame(), {})
