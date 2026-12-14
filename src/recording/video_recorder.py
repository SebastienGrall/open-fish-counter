import json
import re
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

import cv2

from logging_utils.log_manager import get_logger


def make_safe_filename(value):
    value = str(value).strip()

    if not value:
        return "Station"

    normalized_value = unicodedata.normalize(
        "NFKD",
        value,
    )

    ascii_value = normalized_value.encode(
        "ascii",
        "ignore",
    ).decode("ascii")

    safe_value = re.sub(
        r"[\s\-]+",
        "_",
        ascii_value,
    )

    safe_value = re.sub(
        r"[^A-Za-z0-9_]",
        "",
        safe_value,
    )

    safe_value = re.sub(
        r"_+",
        "_",
        safe_value,
    )

    safe_value = safe_value.strip("._")

    return safe_value or "Station"


# Colonnes des zones en mouvement de la trace (MotionDetector.extract_blobs).
MOTION_BLOB_FIELDS = ("x", "y", "width", "height", "area", "cx", "cy")


class VideoRecorder:
    # Version du JSON video_part. Les champs ajoutés depuis (paramètres
    # de détection, trace...) sont facultatifs : un lecteur du schéma 1
    # les ignore, la version ne change donc pas.
    METADATA_SCHEMA_VERSION = 1

    # Version du JSON motion_trace (record_type distinct, ignoré par
    # les lecteurs qui ne le connaissent pas).
    MOTION_TRACE_SCHEMA_VERSION = 1

    def __init__(
        self,
        recordings_directory,
        fps=25.0,
        max_video_duration_seconds=600.0,
    ):
        self.recordings_directory = Path(recordings_directory)

        self.fps = max(0.001, float(fps))
        self.max_video_duration_seconds = max(
            1.0,
            float(max_video_duration_seconds),
        )

        self.logger = get_logger("recorder")

        # Etat de la partie vidéo courante.
        self.writer = None
        self.output_path = None
        self.frame_size = None
        self.frame_count = 0
        self.part_start_time = None
        self.part_number = 0

        # Etat global de l'événement.
        self.station_name = "Station"
        self.safe_station_name = "Station"
        self.video_start_time = None
        self.event_detection_time = None
        self.event_id = None
        self.event_base_name = None
        self.videos_directory = None
        self.event_total_frame_count = 0
        self.event_max_video_duration_seconds = None
        self.event_max_frames_per_part = None

        # Contexte de l'événement (version, réglages) recopié dans
        # chaque JSON video_part, et trace de détection par image.
        self.event_context = None
        self.event_trigger_frame_index = None
        self.part_first_event_frame_index = 0
        self.part_records = []

    @property
    def is_recording(self):
        return self.writer is not None

    def set_max_video_duration_seconds(self, value):
        """Configure la durée des prochains événements."""
        self.max_video_duration_seconds = max(
            1.0,
            float(value),
        )

    def start(
        self,
        pre_event_frames,
        video_start_time=None,
        fps=None,
        station_name="Station",
        pre_event_records=None,
        event_context=None,
    ):
        """
        Démarre un événement avec les images du pré-buffer.

        pre_event_records : trace de détection de chaque image du
        pré-buffer (même ordre, None si inconnue). La dernière image
        est celle qui a déclenché l'événement.

        event_context : informations recopiées dans chaque JSON
        video_part (version du logiciel, réglages de détection et de
        la caméra, modèles en direct).
        """
        if self.is_recording:
            return False

        if not pre_event_frames:
            self.logger.warning("Impossible de démarrer : le pré-buffer est vide.")
            return False

        if fps is not None and fps > 0:
            self.fps = float(fps)

        first_frame = pre_event_frames[0]
        height, width = first_frame.shape[:2]
        self.frame_size = (width, height)

        if video_start_time is None:
            video_start_time = datetime.now().astimezone()

        self.video_start_time = video_start_time
        self.event_detection_time = datetime.now().astimezone()

        self.station_name = str(station_name).strip() or "Station"
        self.safe_station_name = make_safe_filename(self.station_name)

        event_timestamp = self.video_start_time.strftime("%Y%m%d_%H%M%S_%f")[:-3]

        self.event_id = f"{self.safe_station_name}_{event_timestamp}"
        self.event_base_name = (
            f"{self.safe_station_name}_{self.video_start_time.strftime('%Y%m%d_%H%M%S')}"
        )

        station_directory = self.recordings_directory / self.safe_station_name
        day_directory = station_directory / self.video_start_time.strftime("%Y-%m-%d")
        self.videos_directory = day_directory / "videos"
        snapshots_directory = day_directory / "snapshots"

        self.videos_directory.mkdir(
            parents=True,
            exist_ok=True,
        )
        snapshots_directory.mkdir(
            parents=True,
            exist_ok=True,
        )

        # La durée est figée pour tout l'événement.
        self.event_max_video_duration_seconds = self.max_video_duration_seconds
        self.event_max_frames_per_part = max(
            1,
            int(round(self.event_max_video_duration_seconds * self.fps)),
        )

        self.event_total_frame_count = 0
        self.part_number = 0

        self.event_context = dict(event_context or {})
        self.event_trigger_frame_index = len(pre_event_frames) - 1

        if not self._open_next_part():
            self._reset_event_state()
            return False

        self.logger.info(
            "Démarrage événement | event_id=%s | fps=%.3f | "
            "resolution=%dx%d | durée_max_partie=%.1f s",
            self.event_id,
            self.fps,
            self.frame_size[0],
            self.frame_size[1],
            self.event_max_video_duration_seconds,
        )

        records = list(pre_event_records or [])
        records += [None] * (len(pre_event_frames) - len(records))

        for frame, record in zip(pre_event_frames, records, strict=False):
            if not self.write_frame(frame, record):
                self.stop()
                return False

        return True

    def write_frame(self, frame, record=None):
        """
        Ajoute une image à la partie courante. record est sa trace de
        détection (dictionnaire), écrite dans le JSON motion_trace à
        la position exacte de l'image dans la vidéo.
        """
        if not self.is_recording:
            return False

        if self.frame_count >= self.event_max_frames_per_part:
            if not self._rotate_part():
                return False

        height, width = frame.shape[:2]

        if (width, height) != self.frame_size:
            frame = cv2.resize(
                frame,
                self.frame_size,
            )

        self.writer.write(frame)
        self.part_records.append(record)
        self.frame_count += 1
        self.event_total_frame_count += 1

        return True

    def stop(self):
        if not self.is_recording:
            return None

        event_end_time = datetime.now().astimezone()
        last_output_path = self.output_path

        self._close_current_part(
            part_end_time=event_end_time,
        )

        self.logger.info(
            "Événement terminé | event_id=%s | images=%d",
            self.event_id,
            self.event_total_frame_count,
        )

        self._reset_event_state()

        return last_output_path

    def _open_next_part(self):
        self.part_number += 1
        self.frame_count = 0
        self.part_records = []
        self.part_first_event_frame_index = self.event_total_frame_count

        self.part_start_time = self.video_start_time + timedelta(
            seconds=(self.event_total_frame_count / self.fps)
        )

        filename = f"{self.event_base_name}_part{self.part_number:03d}.mp4"
        self.output_path = self.videos_directory / filename

        fourcc = cv2.VideoWriter_fourcc(*"mp4v")
        writer = cv2.VideoWriter(
            str(self.output_path),
            fourcc,
            self.fps,
            self.frame_size,
        )

        if not writer.isOpened():
            writer.release()
            self.logger.error(
                "Impossible d'ouvrir la partie vidéo : %s",
                self.output_path,
            )
            self.writer = None
            self.output_path = None
            self.part_number -= 1
            return False

        self.writer = writer

        self.logger.info(
            "Partie vidéo démarrée | event_id=%s | partie=%d | fichier=%s",
            self.event_id,
            self.part_number,
            self.output_path,
        )

        return True

    def _rotate_part(self):
        next_part_start_time = self.video_start_time + timedelta(
            seconds=(self.event_total_frame_count / self.fps)
        )

        self._close_current_part(
            part_end_time=next_part_start_time,
        )

        return self._open_next_part()

    def _close_current_part(
        self,
        part_end_time,
    ):
        if self.writer is None:
            return

        output_path = self.output_path
        part_number = self.part_number
        part_frame_count = self.frame_count
        part_start_time = self.part_start_time
        part_records = self.part_records

        self.writer.release()
        self.writer = None

        # La trace est écrite avant le JSON video_part, qui la référence.
        trace_path = self._write_motion_trace(
            output_path=output_path,
            part_number=part_number,
            records=part_records,
        )

        self._write_part_metadata(
            output_path=output_path,
            part_number=part_number,
            part_start_time=part_start_time,
            part_end_time=part_end_time,
            frame_count=part_frame_count,
            records=part_records,
            trace_path=trace_path,
        )

        self.logger.info(
            "Partie vidéo terminée | event_id=%s | partie=%d | fichier=%s | images=%d",
            self.event_id,
            part_number,
            output_path,
            part_frame_count,
        )

        self.output_path = None
        self.frame_count = 0
        self.part_start_time = None
        self.part_records = []

    def _part_trigger_frame_index(self):
        """Index, dans la partie, de l'image de déclenchement (ou None)."""
        if self.event_trigger_frame_index is None:
            return None

        index = self.event_trigger_frame_index - self.part_first_event_frame_index

        if 0 <= index < self.frame_count:
            return index

        return None

    @staticmethod
    def _detection_summary(records):
        """Résumé de la détection sur les images d'une partie."""
        known = [record for record in records if record]

        if not known:
            return None

        triggered_cells = sorted(
            {cell for record in known for cell in record.get("triggered_cells", [])}
        )

        return {
            "frames_with_trace": len(known),
            "frames_with_triggered_cells": sum(
                1 for record in known if record.get("triggered_cells")
            ),
            "max_motion_percent": max(
                float(record.get("max_motion_percent", 0.0)) for record in known
            ),
            "triggered_cells": triggered_cells,
        }

    def _write_motion_trace(self, output_path, part_number, records):
        """
        Écrit la trace de détection image par image de la partie :
        <nom de la vidéo>.motion.json. frame_index est la position de
        l'image dans le MP4 (0 = première image). Rien n'est écrit si
        aucune image n'a de trace.
        """
        if not any(records):
            return None

        frame_width, frame_height = self.frame_size
        frames = []

        for frame_index, record in enumerate(records):
            entry = {
                "frame_index": frame_index,
                "event_frame_index": self.part_first_event_frame_index + frame_index,
            }

            if record:
                entry.update(record)

            frames.append(entry)

        header = {
            "schema_version": self.MOTION_TRACE_SCHEMA_VERSION,
            "record_type": "motion_trace",
            "event_id": self.event_id,
            "station_name": self.station_name,
            "video_file": output_path.name,
            "part_number": part_number,
            "recording_fps": round(self.fps, 3),
            "frame_width": frame_width,
            "frame_height": frame_height,
            "frame_count": len(records),
            "trigger_frame_index": self._part_trigger_frame_index(),
            "blob_fields": list(MOTION_BLOB_FIELDS),
        }

        trace_path = output_path.with_suffix(".motion.json")

        try:
            self._write_text_atomic(
                trace_path,
                format_motion_trace(header, frames),
            )

        except OSError as error:
            self.logger.error(
                "Impossible d'écrire la trace de détection %s : %s",
                trace_path,
                error,
            )
            return None

        return trace_path

    def _write_part_metadata(
        self,
        output_path,
        part_number,
        part_start_time,
        part_end_time,
        frame_count,
        records=(),
        trace_path=None,
    ):
        frame_width, frame_height = self.frame_size

        metadata = {
            "schema_version": self.METADATA_SCHEMA_VERSION,
            "record_type": "video_part",
            "event_id": self.event_id,
            "station_name": self.station_name,
            "video_file": output_path.name,
            "part_number": part_number,
            "event_start_time": self._isoformat(self.video_start_time),
            "event_detection_time": self._isoformat(self.event_detection_time),
            "video_start_time": self._isoformat(part_start_time),
            "video_end_time": self._isoformat(part_end_time),
            "frame_count": frame_count,
            "recording_fps": round(self.fps, 3),
            "frame_width": frame_width,
            "frame_height": frame_height,
            # Champs facultatifs ajoutés sans changer de schéma.
            "first_event_frame_index": self.part_first_event_frame_index,
            "trigger_frame_index": self._part_trigger_frame_index(),
            "detection_summary": self._detection_summary(records),
            "motion_trace_file": trace_path.name if trace_path else None,
            **(self.event_context or {}),
        }

        self._write_json_atomic(
            output_path.with_suffix(".json"),
            metadata,
        )

    @classmethod
    def _write_json_atomic(cls, output_path, data):
        cls._write_text_atomic(
            output_path,
            json.dumps(
                data,
                indent=4,
                ensure_ascii=False,
            ),
        )

    @staticmethod
    def _write_text_atomic(output_path, text):
        # Écriture dans un fichier temporaire puis remplacement : un
        # lecteur ne voit jamais de fichier à moitié écrit.
        temporary_path = output_path.with_name(output_path.name + ".tmp")

        with temporary_path.open(
            "w",
            encoding="utf-8",
        ) as output_file:
            output_file.write(text)

        temporary_path.replace(output_path)

    @staticmethod
    def _isoformat(value):
        if value is None:
            return None

        return value.isoformat(timespec="milliseconds")

    def _reset_event_state(self):
        self.writer = None
        self.output_path = None
        self.frame_size = None
        self.frame_count = 0
        self.part_start_time = None
        self.part_number = 0
        self.station_name = "Station"
        self.safe_station_name = "Station"
        self.video_start_time = None
        self.event_detection_time = None
        self.event_id = None
        self.event_base_name = None
        self.videos_directory = None
        self.event_total_frame_count = 0
        self.event_max_video_duration_seconds = None
        self.event_max_frames_per_part = None
        self.event_context = None
        self.event_trigger_frame_index = None
        self.part_first_event_frame_index = 0
        self.part_records = []


def format_motion_trace(header, frames):
    """
    JSON de la trace : en-tête indenté, puis une ligne compacte par
    image (lisible à l'œil, et bien moins volumineux qu'un JSON
    entièrement indenté).
    """
    lines = ["{"]

    for key, value in header.items():
        lines.append(f"    {json.dumps(key)}: {json.dumps(value, ensure_ascii=False)},")

    frame_lines = [
        "        " + json.dumps(frame, ensure_ascii=False, separators=(",", ":"))
        for frame in frames
    ]

    lines.append('    "frames": [')
    lines.append(",\n".join(frame_lines))
    lines.append("    ]")
    lines.append("}")

    return "\n".join(lines) + "\n"
