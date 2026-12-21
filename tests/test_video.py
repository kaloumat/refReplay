from dataclasses import asdict
import json

import av
import numpy as np
import pytest

from judo_replay.capture import JPEG
from judo_replay.clips import range_clip
from judo_replay.export import ExportJob, TrackSnapshot
from judo_replay.storage import create_session_tracks, open_session_tracks
from judo_replay.video import H264, LOSSLESS


def picture(i, shape=(144, 256, 3)):
    image = np.full(shape, (37, 140, 230), dtype=np.uint8)
    image[30:70, i*3:i*3+30] = (220, 30, 30)
    return image


@pytest.mark.parametrize("profile", [H264, LOSSLESS])
def test_flv_live_random_access_timing_reopen_and_external_playback(tmp_path, profile):
    profile.check_support()
    directory, (store,) = create_session_tracks(tmp_path, ["camera"], recording=asdict(profile))
    assert store.path.name == "camera-1.flv"
    assert not list(directory.glob("*.jfr"))
    manifest = json.loads((directory / "session.json").read_text())
    assert manifest["format_version"] == 2 and manifest["recording"] == asdict(profile)
    # Start offset, variable cadence and one long pause in delivery.
    times = [(43 + i * 36 + (450 if i > 24 else 0)) / 1000 for i in range(40)]
    frames = [picture(i) for i in range(len(times))]

    def check(i, decoded):
        assert decoded.shape == frames[i].shape
        if profile == LOSSLESS:
            np.testing.assert_array_equal(decoded, frames[i])
        else:
            assert np.abs(decoded.astype(float) - frames[i]).mean() < 5
            assert decoded[50, i * 3 + 15, 0] > 190

    try:
        for i, frame in enumerate(frames):
            store.append(frame, times[i])
            assert len(store) == i+1
            check(i, store.read_frame(i))
        for i in (0, 27, 24, 23, 24, 24, 39, 3):
            check(i, store.read_frame(i))
        store.finish()
        check(39, store.read_frame(39))
        with pytest.raises(RuntimeError, match="closed"):
            store.append(frames[0], 4)
    finally:
        store.close()

    assert store.path.stat().st_size < sum(len(JPEG.encode(f)) for f in frames)
    # Normal FLV playback must work without the session metadata or our index.
    with av.open(str(store.path)) as video:
        assert video.format.name == "flv" and video.streams.video[0].codec_context.name == "h264"
        actual_times = []
        for i, frame in enumerate(video.decode(video=0)):
            actual_times.append(float(frame.pts * frame.time_base))
            check(i, frame.to_ndarray(format="bgr24"))
        assert actual_times == pytest.approx(times)

    loaded, = open_session_tracks(directory)
    try:
        assert loaded.snapshot()[0] == pytest.approx(times)
        assert not loaded.recovered_tail
        for i in (39, 1, 21, 20):
            check(i, loaded.read_frame(i))
    finally:
        loaded.close()


def test_lossless_arbitrary_pixels_and_truncated_tail(tmp_path):
    directory, (store,) = create_session_tracks(tmp_path, ["camera"], recording=asdict(LOSSLESS))
    rng = np.random.default_rng(16)
    frames = rng.integers(0, 256, (6, 79, 133, 3), np.uint8)
    try:
        for i, image in enumerate(frames):
            store.append(image, i/15)
            np.testing.assert_array_equal(store.read_frame(i), image)
        with pytest.raises(ValueError, match="resolution"):
            store.append(picture(0), .5)
        with pytest.raises(ValueError, match="timestamp"):
            store.append(frames[0], -1)
        offset, size, _ = store.snapshot()[1][-1]
    finally:
        store.close()
    with store.path.open("r+b") as f:
        f.truncate(offset + size // 2)
    loaded, = open_session_tracks(directory)
    try:
        assert loaded.recovered_tail and len(loaded) == 5
        np.testing.assert_array_equal(loaded.read_frame(4), frames[4])
    finally:
        loaded.close()


def test_video_snapshot_export_after_closing_tracks(tmp_path):
    _, stores = create_session_tracks(tmp_path, ["A", "B"], recording=asdict(H264))
    try:
        for s in stores:
            for i in range(18):
                s.append(picture(i), i / 10)
        snapshots = [TrackSnapshot.capture(s, i) for i, s in enumerate(stores)]
        for s in stores:
            s.append(picture(18), 1.8)
    finally:
        for s in stores:
            s.close()

    clip = range_clip("Hold", .4, 1.8, 0, (0, 1.8))
    job = ExportJob(clip, snapshots, tmp_path / "out", fps=10, container="avi")
    job.start()
    job.join(10)
    assert job.done.is_set() and job.error is None
    assert len(job.outputs) == 2
    assert all(item["frames"] == 13 and item["trimmed"] for item in job.details)
