from dataclasses import asdict, replace
import json

import numpy as np
import pytest

from judo_replay import video
from judo_replay.settings import RecordingPreferences
from judo_replay.storage import create_session_tracks, open_session_tracks
from judo_replay.video import H264, LOSSLESS, VideoWriter, prepare_recording


def test_auto_checks_concurrent_camera_limit_and_keeps_selected_encoder(tmp_path, monkeypatch):
    # Use real FLV encoding and decoding on CPU runners. Simulate a first
    # device with only one available session and a second with two.
    start, finish = VideoWriter._start, VideoWriter.finish
    active, attempts = set(), []

    def open_device(writer, width, height):
        attempts.append((writer.profile.encoder, len(active), width, height))
        if writer.profile.encoder == "h264_nvenc" and active:
            raise OSError("Session limit")
        active.add(writer)
        writer.profile = H264
        start(writer, width, height)

    def close_device(writer):
        active.discard(writer)
        finish(writer)

    monkeypatch.setattr(VideoWriter, "_start", open_device)
    monkeypatch.setattr(VideoWriter, "finish", close_device)
    sizes = [(320, 180), (640, 360)]
    profile = prepare_recording(RecordingPreferences("h264").recording_format, sizes)
    assert profile.encoder == "h264_qsv" and not active
    assert attempts == [(name, i, *size) for name in ("h264_nvenc", "h264_qsv")
                        for i, size in enumerate(sizes)]
    directory, stores = create_session_tracks(tmp_path, ["A", "B"], recording=asdict(profile))
    try:
        for store, (width, height) in zip(stores, sizes):
            assert store.profile == profile
            store.append(np.zeros((height, width, 3), np.uint8), .042)
    finally:
        for store in stores:
            store.close()
    assert not active
    assert json.loads((directory / "session.json").read_text())["recording"]["encoder"] == "h264_qsv"
    monkeypatch.undo()
    # The replay PC can have entirely different hardware.
    for store, size in zip(open_session_tracks(directory), sizes):
        try:
            assert store.read_frame(0).shape[1::-1] == size
        finally:
            store.close()


@pytest.mark.parametrize("encoder", video.HARDWARE_ENCODERS)
def test_specific_device_falls_back_to_x264_for_delayed_frames(monkeypatch, encoder):
    attempts = []
    probe = video.probe_encoders

    def delayed(profile, sizes):
        attempts.append(profile.encoder)
        if profile.encoder == encoder:
            raise OSError("Encoder did not return an immediate packet")
        probe(profile, sizes)

    monkeypatch.setattr(video, "probe_encoders", delayed)
    assert prepare_recording(replace(H264, encoder=encoder), [(320, 180)]) == H264
    assert attempts == [encoder, "libx264"]


def test_odd_size_and_lossless_bypass_hardware(tmp_path, monkeypatch):
    attempts = []
    monkeypatch.setattr(video, "probe_encoders", lambda p, sizes: attempts.append(p.encoder))
    for codec, expected in (("h264", H264), ("h264rgb", LOSSLESS)):
        prefs = RecordingPreferences(codec, encoder="h264_amf")
        assert prepare_recording(prefs.recording_format, [(320, 180), (321, 181)]) == expected
    assert attempts == ["libx264", "libx264rgb"]
    for profile in (replace(H264, encoder="auto"), replace(LOSSLESS, encoder="h264_amf")):
        with pytest.raises(ValueError, match="encoder"):
            create_session_tracks(tmp_path, ["A"], recording=asdict(profile))
    assert not list(tmp_path.iterdir())
