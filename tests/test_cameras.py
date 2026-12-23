from dataclasses import asdict
import json
from types import SimpleNamespace

import cv2
import cv2_enumerate_cameras
import numpy as np
import pytest

from judo_replay import cameras, capture
from judo_replay.clips import range_clip
from judo_replay.export import ExportJob, TrackSnapshot
from judo_replay.storage import create_session_tracks, open_session_tracks
from judo_replay.video import H264


@pytest.mark.parametrize("system, backend, path, identity", [
    ("Windows", cv2.CAP_DSHOW, "USB#CAMERA-A", "usb#camera-a"),
    ("Linux", cv2.CAP_V4L2, "/dev/video3", "/dev/v4l/by-id/usb-abc"),
    ("Darwin", cv2.CAP_AVFOUNDATION, "unique-A", "unique-A"),
])
def test_native_names_use_the_capture_backend_and_device_index(monkeypatch, system, backend, path, identity):
    monkeypatch.setattr(cameras.platform, "system", lambda: system)
    monkeypatch.setattr(cameras, "linux_device_ids", lambda: {path: identity})
    monkeypatch.setattr(cv2, "VideoCapture", lambda index, api: (index, api))

    def enumerate_devices(api):
        assert api == backend
        return [SimpleNamespace(index=3, name="  USB\n  camera ", path=path),
                SimpleNamespace(index=1, name=None, path=None)]

    monkeypatch.setattr(cv2_enumerate_cameras, "enumerate_cameras", enumerate_devices)
    assert capture.open_camera(3) == (3, backend)
    assert cameras.camera_devices() == {3: cameras.Camera(3, "USB camera", identity),
                                        1: cameras.Camera(1, "Camera 1")}


def test_name_query_failure_allows_numbered_inputs(monkeypatch):
    def unavailable(api):
        raise OSError("Driver unavailable")

    monkeypatch.setattr(cv2_enumerate_cameras, "enumerate_cameras", unavailable)
    assert cameras.camera_devices() == {}


@pytest.mark.parametrize("profile", [capture.JPEG, H264])
def test_camera_names_survive_reopen_and_safe_export(tmp_path, profile):
    name = "Žlutá / ..\\ Stůl * 1"
    path, (store,) = create_session_tracks(tmp_path, ["USB camera · #3"], recording=asdict(profile),
                                           camera_names=[name])
    try:
        assert store.camera_name == name
        for i in range(5):
            profile.write(store, np.full((64, 96, 3), 25 * i, np.uint8), i / 10)
    finally:
        store.close()
    track = json.loads((path / "session.json").read_text(encoding="utf-8"))["tracks"][0]
    assert track["name"] == name and track["source"] == "USB camera · #3"
    loaded, = open_session_tracks(path)
    try:
        snapshot = TrackSnapshot.capture(loaded, 0)
    finally:
        loaded.close()
    job = ExportJob(range_clip("Throw", 0, .4, 0, (0, .4)), [snapshot], tmp_path / "out", 10, "avi")
    job.run()
    assert job.error is None
    output, = job.outputs
    assert output.parent == tmp_path / "out" and output.name.endswith("-Žlutá-Stůl-1-angle-1.avi")
    metadata, = output.parent.glob("*.json")
    item, = json.loads(metadata.read_text(encoding="utf-8"))["exports"]
    assert item["camera_name"] == name and item["angle"] == 1


def test_legacy_or_invalid_track_names_fall_back_to_angles(tmp_path):
    path, stores = create_session_tracks(tmp_path, ["camera", "camera"])
    for store in stores:
        store.close()
    file = path / "session.json"
    manifest = json.loads(file.read_text())
    del manifest["tracks"][0]["name"]
    manifest["tracks"][1]["name"] = ["bad"]
    file.write_text(json.dumps(manifest))
    stores = open_session_tracks(path)
    try:
        assert [s.camera_name for s in stores] == ["Angle 1", "Angle 2"]
    finally:
        for store in stores:
            store.close()
