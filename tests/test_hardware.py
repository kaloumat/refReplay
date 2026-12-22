"""Estimate storage from actual track bytes and measured input rates."""
from dataclasses import replace
from threading import Event
from types import SimpleNamespace

import numpy as np
import pytest

from judo_replay import hardware
from judo_replay.capture import JPEG, WEBP
from judo_replay.hardware import Cancelled, Report, Sample, Trial, collect_samples, run_check
from judo_replay.storage import HEADER, MAGIC
from judo_replay.video import H264, LOSSLESS


def test_recommendation_requires_headroom_then_prefers_capacity_resolution_and_size():
    failed = Trial("broken", error="Cannot decode")
    slow = Trial("slow", (10,), load=.81)
    compact = Trial("webp", (60, 30), load=.3, full_size=False)
    jpeg = Trial("jpeg", (150, 100), load=.1)
    h264 = Trial("h264", (90, 50), load=.8)
    trials = (failed, slow, compact, jpeg, h264)
    assert Report((), trials, 500).recommendation is h264
    assert Report((), trials, 140).recommendation is h264
    assert Report((), trials, 139).recommendation is compact
    assert Report((), trials, 50).recommendation is h264
    assert Report((), (slow, failed), 500).recommendation is None


@pytest.fixture
def samples(monkeypatch):
    frames = [np.full((64, 96, 3), i * 10, np.uint8) for i in range(15)]
    pair = [Sample(frames, 30, False), Sample(frames, 15, False)]
    monkeypatch.setattr(hardware, "collect_samples", lambda workers, count, cancel: pair[:count])
    return pair


def test_two_angle_estimates_use_saved_bytes_and_input_rate(tmp_path, monkeypatch, samples):
    existing = tmp_path / "session.json"
    existing.write_text("unchanged")
    stages = []
    profiles = [JPEG, H264, LOSSLESS, replace(WEBP, max_edge=48, quality=80)]
    monkeypatch.setattr(hardware.shutil, "disk_usage", lambda path: SimpleNamespace(free=10**9))
    report = run_check(tmp_path, [], 2, profiles, Event(), stages.append)
    assert stages[1:] == [p.codec for p in profiles]
    assert report.inputs == (((96, 64), 30, False), ((96, 64), 15, False))
    assert report.available == 10**9 - hardware.RESERVE
    assert [t.full_size for t in report.trials] == [True, True, True, False]
    assert report.trials[1].encoder == "libx264"
    for trial in report.trials:
        assert not trial.error and trial.load > 0
        assert trial.total == sum(trial.hourly_bytes) > 0
    frames = samples[0].frames
    size = len(MAGIC) + sum(HEADER.size + len(JPEG.encode(f)) for f in frames)
    assert report.trials[0].hourly_bytes == (size * 7200, size * 3600)
    assert list(tmp_path.iterdir()) == [existing]
    assert existing.read_text() == "unchanged"


def test_failed_format_does_not_block_others(tmp_path, samples, monkeypatch):
    original = type(JPEG).write

    def write(profile, *args):
        if profile == JPEG:
            raise OSError("Test encoder unavailable")
        original(profile, *args)

    monkeypatch.setattr(type(JPEG), "write", write)
    report = run_check(tmp_path, [], 1, [JPEG, WEBP], Event(), lambda stage: None)
    assert "unavailable" in report.trials[0].error
    assert report.trials[1].total > 0 and report.trials[1].full_size
    assert not list(tmp_path.iterdir())


def test_cancellation_during_encoding_removes_temporary_files(tmp_path, samples, monkeypatch):
    cancel = Event()
    original = type(JPEG).write

    def write(profile, store, frame, timestamp):
        original(profile, store, frame, timestamp)
        cancel.set()

    monkeypatch.setattr(type(JPEG), "write", write)
    with pytest.raises(Cancelled):
        run_check(tmp_path, [], 1, [JPEG], cancel, lambda stage: None)
    assert not list(tmp_path.iterdir())


def test_low_disk_space_fails_before_creating_a_session(tmp_path, samples, monkeypatch):
    monkeypatch.setattr(hardware.shutil, "disk_usage", lambda path: SimpleNamespace(free=hardware.RESERVE))
    with pytest.raises(OSError, match="free space"):
        run_check(tmp_path, [], 1, [JPEG], Event(), lambda stage: None)
    assert not list(tmp_path.iterdir())


def test_live_preview_rates_and_memory_limit(monkeypatch):
    # Simulate different frame rates without a physical device or timing sleeps.
    tick = 0

    def advance(seconds):
        nonlocal tick
        tick += 1

    monkeypatch.setattr(hardware, "time", SimpleNamespace(monotonic=lambda: tick / 30))
    frame = np.zeros((64, 96, 3), np.uint8)
    monkeypatch.setattr(hardware, "MAX_SAMPLE_BYTES", 2 * frame.nbytes * 17)
    workers = [SimpleNamespace(source=0, finished=Event(), snapshot=lambda: (tick, frame)),
               SimpleNamespace(source="demo-2", finished=Event(), snapshot=lambda: (tick // 2, frame))]
    cancel = SimpleNamespace(is_set=lambda: False, wait=advance)
    first, second = collect_samples(workers, 2, cancel)
    assert not first.demo and second.demo
    assert (first.fps, second.fps) == (30, 15)
    assert len(first.frames) == len(second.frames) == 15

    workers[1].finished.set()
    with pytest.raises(RuntimeError, match="Angle 2 disconnected"):
        collect_samples(workers, 2, cancel)
    workers[0].snapshot = lambda: (1, frame)
    with pytest.raises(RuntimeError, match="No steady input"):
        collect_samples(workers[:1], 1, cancel)
