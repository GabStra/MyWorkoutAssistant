from __future__ import annotations

import json
import struct
from pathlib import Path
from uuid import uuid4

import numpy as np
import pytest

from motion_annotation_pkg.frames import build_sensor_frames
from motion_annotation_pkg.loader import (
    _decode_binary_chunk,
    _load_chunk,
    copy_export_into_workspace,
    load_export_bundle,
)
from motion_annotation_pkg.pipeline import (
    build_dataset_index,
    finalize_review_session,
    load_review_session,
    prepare_review_session,
    save_review_session,
    validate_review_session,
)


def test_loader_parses_export_bundle(tmp_path: Path) -> None:
    export_dir = _write_export_bundle(tmp_path)

    bundle = load_export_bundle(export_dir)

    assert bundle["metadata"]["session"]["id"] == "session-1"
    assert [event["eventType"] for event in bundle["events"]] == [
        "entered_set",
        "set_completed",
        "entered_set",
        "timer_started",
        "timer_finished",
        "rest_started",
    ]
    assert set(bundle["sensor_chunks"]) == {"chunk_00001.csv", "chunk_00002.csv"}


def test_binary_chunk_decoder_matches_kotlin_encoder_layout(tmp_path: Path) -> None:
    samples = [
        (0, 1_731_846_000_000, 452_811_234_567_890, 3, 0, 0.1234567, -9.8765432, 3.5, None),
        (1, 1_731_846_000_020, 452_811_254_567_890, 3, 0, 0.01, -0.02, 0.03, None),
        (2, 1_731_846_000_015, 452_811_274_567_890, 3, 0, 0.5, 0.6, 0.7, 0.9),
        (3, 1_731_846_000_030, 452_811_294_567_890, 3, 0, 72.0, np.nan, np.nan, None),
    ]

    decoded = _decode_binary_chunk(_encode_binary_chunk(samples, version=2))

    assert [str(name) for name in decoded["sensorType"]] == [
        "ACCELEROMETER", "GYROSCOPE", "ROTATION_VECTOR", "HEART_RATE"
    ]
    assert list(decoded["epochTimeMs"]) == [sample[1] for sample in samples]
    assert list(decoded["elapsedRealtimeNanos"]) == [sample[2] for sample in samples]
    assert list(decoded["accuracy"]) == [3, 3, 3, 3]
    assert list(decoded["sampleSource"]) == ["UNSPECIFIED"] * len(samples)
    for axis_index, axis in enumerate(("x", "y", "z")):
        assert np.array_equal(
            decoded[axis].view(np.uint8),
            np.array([np.float32(sample[5 + axis_index]) for sample in samples]).view(np.uint8),
        )
    assert np.array_equal(
        decoded["w"].view(np.uint8),
        np.array([np.nan, np.nan, np.float32(0.9), np.nan], dtype=np.float32).view(np.uint8),
    )


def test_v3_cycling_power_keeps_units_and_is_not_heart_rate() -> None:
    decoded = _decode_binary_chunk(_encode_binary_chunk([
        (8, 1000, 1000000000, 0, 5, 250.0, 90.0, 49.0, None),
        (3, 1000, 1000000000, 3, 4, 70.0, np.nan, np.nan, None),
    ], version=3))
    assert list(decoded["sensorType"]) == ["CYCLING_POWER", "HEART_RATE"]
    assert list(decoded["sampleSource"]) == ["BLE_CYCLING_POWER", "WHOOP_BLE"]
    assert decoded["x"][0] == 250.0
    assert decoded["y"][0] == 90.0
    assert decoded["z"][0] == 49.0


def test_v3_chunk_source_column_and_multi_source_frames_never_conflate(tmp_path: Path) -> None:
    samples = [
        (0, 1_000, 1_000_000_000, 3, 0, 0.0, 0.0, 9.81, None),
        (0, 1_001, 2_000_000_000, 3, 0, 0.0, 0.0, 9.82, None),
        (0, 1_002, 3_000_000_000, 3, 0, 0.0, 0.0, 9.83, None),
        (3, 1_000, 1_000_000_000, 3, 1, 150.0, np.nan, np.nan, None),
        (3, 1_002, 3_000_000_000, 3, 1, 140.0, np.nan, np.nan, None),
        (3, 1_000, 1_000_000_000, 3, 2, 100.0, np.nan, np.nan, None),
        (3, 1_002, 3_000_000_000, 3, 2, 90.0, np.nan, np.nan, None),
        (3, 1_001, 2_000_000_000, 3, 3, 80.0, np.nan, np.nan, None),
        (3, 1_001, 2_000_000_000, 3, 4, 70.0, np.nan, np.nan, None),
    ]

    decoded = _decode_binary_chunk(_encode_binary_chunk(samples, version=3))

    assert list(decoded["sampleSource"]) == [
        "UNSPECIFIED", "UNSPECIFIED", "UNSPECIFIED",
        "WATCH_SENSOR", "WATCH_SENSOR", "SAMSUNG_HEALTH", "SAMSUNG_HEALTH",
        "POLAR_BLE", "WHOOP_BLE",
    ]
    frames = build_sensor_frames(
        {
            "metadata": {"sensorConfig": {"sampleRateHz": 1}},
            "sensor_chunks": {"chunk.bin": decoded},
        }
    )

    assert "ACCELEROMETER" in frames.frames
    assert "HEART_RATE" not in frames.frames
    assert set(frames.heart_rate_frames()) == {
        "WATCH_SENSOR", "SAMSUNG_HEALTH", "POLAR_BLE", "WHOOP_BLE"
    }
    watch = frames.frame("HEART_RATE", source="WATCH_SENSOR")
    samsung = frames.frame("HEART_RATE", source="SAMSUNG_HEALTH")
    assert watch is not None and samsung is not None
    # Each frame interpolates only its own source (no cross-source median).
    assert watch["x"][0] == pytest.approx(150.0)
    assert samsung["x"][0] == pytest.approx(100.0)
    with pytest.raises(ValueError, match="multiple sources"):
        frames.frame("HEART_RATE")


def test_csv_chunk_reads_optional_sample_source_and_defaults_unspecified(tmp_path: Path) -> None:
    path = tmp_path / "chunk.csv"
    path.write_text(
        "sensorType,epochTimeMs,elapsedRealtimeNanos,accuracy,sampleSource,x,y,z,w\n"
        "HEART_RATE,1000,1000000000,3,WATCH_SENSOR,150.0,,,\n"
        "HEART_RATE,2000,2000000000,3,,140.0,,,\n",
        encoding="utf-8",
    )

    decoded = _load_chunk(path)

    assert list(decoded["sampleSource"]) == ["WATCH_SENSOR", "UNSPECIFIED"]


def test_prepare_review_session_writes_review_json_and_signals(tmp_path: Path) -> None:
    export_dir = _write_export_bundle(tmp_path)
    workspace = tmp_path / "workspace"
    session_dir = copy_export_into_workspace(export_dir, workspace)

    review_path = prepare_review_session(session_dir)
    review_session = json.loads(review_path.read_text(encoding="utf-8"))
    signals = np.load(session_dir / "signals.npz")

    assert review_session["session_id"] == "session-1"
    assert {"rep_based", "timed_no_rep", "rest"} <= {entry["annotation_kind"] for entry in review_session["reviewed_sets"]}
    assert np.all(np.diff(signals["timestamps_nanos"]) > 0)
    assert "proposal_scores" not in signals


def test_finalize_review_session_writes_training_pair_and_dataset_index(tmp_path: Path) -> None:
    export_dir = _write_export_bundle(tmp_path)
    workspace = tmp_path / "workspace"
    session_dir = copy_export_into_workspace(export_dir, workspace)
    prepare_review_session(session_dir)
    review_session = load_review_session(session_dir)
    rep_set = next(entry for entry in review_session["reviewed_sets"] if entry["annotation_kind"] == "rep_based")
    rep_set["exercise_id"] = "exercise-rep"
    save_review_session(session_dir, review_session)

    finalized_dir = finalize_review_session(session_dir)
    session_payload = json.loads((finalized_dir / "session.json").read_text(encoding="utf-8"))
    signals = np.load(finalized_dir / "signals.npz")

    assert session_payload["session_id"] == "session-1"
    assert len(session_payload["reviewed_sets"]) == 3
    assert set(session_payload.keys()) == {"schema_version", "session_id", "reviewed_sets"}
    assert session_payload["reviewed_sets"][0]["class_label"] == "exercise-rep"
    assert session_payload["reviewed_sets"][1]["class_label"] == "timed_no_rep"
    assert "movement_energy" in signals
    assert "proposal_scores" not in signals

    index_path = build_dataset_index(workspace)
    index_payload = json.loads(index_path.read_text(encoding="utf-8"))
    assert index_payload["sessions"][0]["session_id"] == "session-1"


def test_validate_review_session_rejects_rep_markers_on_no_rep_sets(tmp_path: Path) -> None:
    export_dir = _write_export_bundle(tmp_path)
    workspace = tmp_path / "workspace"
    session_dir = copy_export_into_workspace(export_dir, workspace)
    prepare_review_session(session_dir)
    review_session = load_review_session(session_dir)
    timed_set = next(entry for entry in review_session["reviewed_sets"] if entry["annotation_kind"] == "timed_no_rep")
    timed_set["rep_count"] = 1
    timed_set["rep_markers"] = [{"rep_index": 1, "start": 1, "peak": 2, "end": 3}]

    with pytest.raises(ValueError, match="cannot include rep markers"):
        validate_review_session(review_session)


def test_validate_review_session_rejects_out_of_range_or_overlapping_rep_markers(tmp_path: Path) -> None:
    export_dir = _write_export_bundle(tmp_path)
    workspace = tmp_path / "workspace"
    session_dir = copy_export_into_workspace(export_dir, workspace)
    prepare_review_session(session_dir)
    review_session = load_review_session(session_dir)
    rep_set = next(entry for entry in review_session["reviewed_sets"] if entry["annotation_kind"] == "rep_based")
    rep_set["rep_markers"] = [
        {"rep_index": 1, "start": rep_set["start_time"], "peak": rep_set["start_time"] + 1, "end": rep_set["start_time"] + 5},
        {"rep_index": 2, "start": rep_set["start_time"] + 4, "peak": rep_set["start_time"] + 6, "end": rep_set["end_time"]},
    ]
    rep_set["rep_count"] = 2

    with pytest.raises(ValueError, match="overlapping rep markers"):
        validate_review_session(review_session)


def _write_export_bundle(tmp_path: Path) -> Path:
    export_dir = tmp_path / "export"
    export_dir.mkdir(parents=True, exist_ok=True)
    metadata = {
        "schemaVersion": 2,
        "session": {
            "id": "session-1",
            "workoutId": str(uuid4()),
            "workoutHistoryId": str(uuid4()),
            "status": "COMPLETED",
            "startedAtEpochMs": 1_000,
            "endedAtEpochMs": 9_000,
            "deviceManufacturer": "Google",
            "deviceModel": "Pixel Watch",
            "deviceName": "pixel_watch",
            "appVersion": "1.0.0",
            "sessionDirectoryName": "session-1",
        },
        "sensorConfig": {
            "sampleRateHz": 10,
            "chunkSampleCount": 4,
            "enabledSensors": ["ACCELEROMETER", "GYROSCOPE", "ROTATION_VECTOR"],
        },
        "workoutContext": {
            "workoutId": str(uuid4()),
            "workoutHistoryId": str(uuid4()),
            "orderedExerciseCandidates": [
                {
                    "exerciseId": "exercise-rep",
                    "exerciseName": "Squat",
                    "exerciseType": "WEIGHT",
                    "supersetId": None,
                    "executionOrder": 0,
                    "noRepExpected": False,
                },
                {
                    "exerciseId": "exercise-timed",
                    "exerciseName": "Run",
                    "exerciseType": "COUNTUP",
                    "supersetId": None,
                    "executionOrder": 1,
                    "noRepExpected": True,
                },
            ],
        },
        "coarseReviewedSegments": [
            _segment("segment-1", 0, 1_000_000_000, 3_000_000_000, "exercise-rep", "Squat", "WEIGHT", False, "EXERCISE"),
            _segment("segment-2", 1, 4_000_000_000, 7_000_000_000, "exercise-timed", "Run", "COUNTUP", True, "EXERCISE"),
            _segment("segment-3", 2, 7_500_000_000, 8_500_000_000, "exercise-timed", "Run", "COUNTUP", True, "REST"),
        ],
        "rawSensorFiles": [{"fileName": "chunk_00001.csv"}, {"fileName": "chunk_00002.csv"}],
        "eventsFile": "events.csv",
        "exportedChunkFiles": ["chunk_00001.csv", "chunk_00002.csv"],
    }
    (export_dir / "metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    (export_dir / "events.csv").write_text(
        "eventType,epochTimeMs,elapsedRealtimeNanos,stateName,exerciseId,exerciseName,setId,setIndex,exerciseType,noRepExpected,segmentId,reviewStatus,notes\n"
        "entered_set,1000,1000000000,Set,exercise-rep,Squat,set-1,0,WEIGHT,false,segment-1,,\n"
        "set_completed,3000,3000000000,Set,exercise-rep,Squat,set-1,0,WEIGHT,false,segment-1,,\n"
        "entered_set,4000,4000000000,Set,exercise-timed,Run,set-2,0,COUNTUP,true,segment-2,,\n"
        "timer_started,4000,4000000000,Set,exercise-timed,Run,set-2,0,COUNTUP,true,segment-2,,\n"
        "timer_finished,7000,7000000000,Set,exercise-timed,Run,set-2,0,COUNTUP,true,segment-2,,\n"
        "rest_started,7500,7500000000,Rest,exercise-timed,Run,set-rest,0,COUNTUP,true,segment-3,,\n",
        encoding="utf-8",
    )
    chunk_header = "sensorType,epochTimeMs,elapsedRealtimeNanos,accuracy,x,y,z,w\n"
    (export_dir / "chunk_00001.csv").write_text(
        chunk_header
        + "ACCELEROMETER,1000,1000000000,3,0.0,0.1,1.0,\n"
        + "GYROSCOPE,1000,1000000000,3,0.0,0.0,0.1,\n"
        + "ACCELEROMETER,2000,2000000000,3,0.4,0.5,1.4,\n"
        + "GYROSCOPE,2000,2000000000,3,0.2,0.1,0.1,\n",
        encoding="utf-8",
    )
    (export_dir / "chunk_00002.csv").write_text(
        chunk_header
        + "ACCELEROMETER,3000,3000000000,3,1.0,0.8,1.2,\n"
        + "GYROSCOPE,3000,3000000000,3,0.4,0.2,0.1,\n"
        + "ACCELEROMETER,4000,4000000000,3,0.2,0.2,1.1,\n"
        + "GYROSCOPE,4000,4000000000,3,0.1,0.1,0.1,\n"
        + "ACCELEROMETER,5000,5000000000,3,0.0,0.0,1.0,\n"
        + "GYROSCOPE,5000,5000000000,3,0.0,0.0,0.0,\n"
        + "ROTATION_VECTOR,5000,5000000000,3,0.0,0.0,0.0,1.0\n",
        encoding="utf-8",
    )
    return export_dir


def _encode_binary_chunk(
    samples: list[tuple[int, int, int, int, int, float, float, float, float | None]],
    *,
    version: int,
) -> bytes:
    """Build the Kotlin v2/v3 columnar layout used by MotionCaptureChunkFormat."""
    assert version in (2, 3)
    magic = b"MCF2" if version == 2 else b"MCF3"
    payload = bytearray(magic + bytes([version]) + struct.pack("<Hqq", len(samples), samples[0][1], samples[0][2]))
    payload += bytes(sample[0] for sample in samples)
    payload += bytes(sample[3] for sample in samples)
    if version == 3:
        payload += bytes(sample[4] for sample in samples)
    for column in (1, 2):
        previous = samples[0][column]
        for sample in samples:
            payload += _zigzag_varint(sample[column] - previous)
            previous = sample[column]
    for axis in range(4):
        for byte_index in range(4):
            for sample in samples:
                value = float("nan") if sample[5 + axis] is None else sample[5 + axis]
                bits = struct.unpack("<I", struct.pack("<f", value))[0]
                payload.append((bits >> (byte_index * 8)) & 0xFF)
    return bytes(payload)


def _zigzag_varint(value: int) -> bytes:
    remaining = ((value << 1) ^ (value >> 63)) & 0xFFFFFFFFFFFFFFFF
    out = bytearray()
    while True:
        byte = remaining & 0x7F
        remaining >>= 7
        out.append(byte | (0x80 if remaining else 0))
        if not remaining:
            return bytes(out)


def _segment(
    segment_id: str,
    sequence_index: int,
    start_nanos: int,
    end_nanos: int,
    exercise_id: str,
    exercise_name: str,
    exercise_type: str,
    no_rep_expected: bool,
    label_kind: str,
) -> dict[str, object]:
    label = {
        "kind": label_kind,
        "stateName": "Rest" if label_kind == "REST" else "Set",
        "exerciseId": exercise_id,
        "exerciseName": exercise_name,
        "setId": f"set-{sequence_index}",
        "setIndex": sequence_index,
        "exerciseType": exercise_type,
        "supersetId": None,
        "noRepExpected": no_rep_expected,
        "isWarmupSet": False,
        "isCalibrationSet": False,
        "isAutoRegulationSet": False,
        "isIntraSetRest": label_kind == "REST",
    }
    return {
        "id": segment_id,
        "sessionId": "session-1",
        "sequenceIndex": sequence_index,
        "startedAtEpochMs": start_nanos // 1_000_000,
        "endedAtEpochMs": end_nanos // 1_000_000,
        "startedAtElapsedRealtimeNanos": start_nanos,
        "endedAtElapsedRealtimeNanos": end_nanos,
        "stateName": label["stateName"],
        "autoLabel": label,
        "correctedLabel": None,
        "reviewStatus": "CONFIRMED",
        "chunkFileNames": ["chunk_00001.csv", "chunk_00002.csv"],
    }
