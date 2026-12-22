"""Short, local recording trials using the same footage for every format."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from dataclasses import asdict, dataclass
from pathlib import Path
import shutil
import tempfile
import time

from .capture import CaptureSettings, demo_frame
from .storage import create_session_tracks
from .video import H264, KEYFRAME_INTERVAL, prepare_recording


MAX_SAMPLE_BYTES = 192 * 1024**2
RESERVE = CaptureSettings.minimum_free_bytes
MAX_LOAD = .80  # Allow time for capture, rendering and other work.


@dataclass(frozen=True)
class Sample:
    frames: list
    fps: float
    demo: bool

    @property
    def size(self):
        return self.frames[0].shape[1::-1]


@dataclass(frozen=True)
class Trial:
    codec: str
    hourly_bytes: tuple = ()
    load: float = 0.
    full_size: bool = True
    error: str = ""
    encoder: str = ""

    @property
    def total(self):
        return sum(self.hourly_bytes)


@dataclass(frozen=True)
class Report:
    inputs: tuple
    trials: tuple
    available: int

    @property
    def recommendation(self):
        eligible = [t for t in self.trials if not t.error and t.total and t.load <= MAX_LOAD]
        # Prefer an hour of capacity, then preserve resolution, then save space.
        return min(eligible, default=None, key=lambda t: (
            t.total > self.available, not t.full_size, t.total))


class Cancelled(Exception):
    pass


def check_cancel(cancel):
    if cancel.is_set():
        raise Cancelled("Check cancelled.")


def collect_samples(workers, count, cancel):
    """Observe connected previews without attaching to the recording pipeline."""
    if not workers:
        # Match the selected number of inputs without opening any camera.
        samples = []
        for angle in range(1, count + 1):
            frames = []
            for i in range(30):
                check_cancel(cancel)
                frames.append(demo_frame(i, angle))
            samples.append(Sample(frames, 30, True))
        return samples

    start = time.monotonic()
    initial = [w.snapshot() for w in workers]
    if any(frame is None for _, frame in initial):
        raise RuntimeError("Wait for the camera previews and try again.")
    frame_bytes = sum(frame.nbytes for _, frame in initial)
    # Prefer whole H.264 keyframe intervals when memory permits.
    limit = min(3 * KEYFRAME_INTERVAL, MAX_SAMPLE_BYTES // frame_bytes)
    if limit < 2:
        raise RuntimeError("Input resolution is too large to sample safely.")
    if limit >= KEYFRAME_INTERVAL:
        limit -= limit % KEYFRAME_INTERVAL
    frames = [[frame] for _, frame in initial]
    revisions = [rev for rev, _ in initial]
    last = [start] * count
    while time.monotonic() - start < 2:
        check_cancel(cancel)
        for i, worker in enumerate(workers):
            if worker.finished.is_set():
                raise RuntimeError(f"Angle {i+1} disconnected during the check.")
            revision, image = worker.snapshot()
            if revision != revisions[i]:
                if image.shape != frames[i][0].shape:
                    raise RuntimeError(f"Angle {i+1} changed resolution. Run the check again.")
                revisions[i], last[i] = revision, time.monotonic()
                if len(frames[i]) < limit:
                    frames[i].append(image)
        if time.monotonic() - start >= 1 and all(len(f) >= limit for f in frames):
            break
        cancel.wait(.002)

    samples = []
    for i, worker in enumerate(workers):
        if len(frames[i]) < 2 or time.monotonic() - last[i] > .5:
            raise RuntimeError(f"No steady input from angle {i+1}. Check the camera and try again.")
        fps = (revisions[i] - initial[i][0]) / (last[i] - start)
        samples.append(Sample(frames[i], fps, worker.source in ("demo", "demo-2")))
    return samples


def measure_angle(profile, sample, store, cancel):
    # Run as fast as possible. Frame timestamps and storage estimates must
    # reflect the input rate, not the speed of the benchmark machine.
    start = time.perf_counter()
    for i, image in enumerate(sample.frames):
        check_cancel(cancel)
        profile.write(store, image, i / sample.fps)
    store.finish()  # Include flushing the recording to the selected drive.
    elapsed = time.perf_counter() - start
    if len(store) != len(sample.frames):
        raise OSError("Some test frames were not written.")
    decoded = store.read_frame(len(store) - 1)
    duration = len(store) / sample.fps
    return (store.path.stat().st_size * 3600 / duration,
            elapsed / duration, decoded.shape[1::-1] == sample.size)


def measure_format(root, samples, profile, cancel):
    profile = prepare_recording(profile, [sample.size for sample in samples])
    with ExitStack() as stack:
        _, stores = create_session_tracks(root, ["check"] * len(samples), recording=asdict(profile))
        for store in stores:
            stack.callback(store.close)
        with ThreadPoolExecutor(max_workers=len(samples)) as pool:
            jobs = [pool.submit(measure_angle, profile, sample, store, cancel)
                    for sample, store in zip(samples, stores)]
            rates, loads, full = zip(*(job.result() for job in jobs))
        return Trial(profile.codec, rates, max(loads), all(full),
                     encoder=profile.encoder if profile.codec == H264.codec else "")


def run_check(root, workers, count, profiles, cancel, progress):
    if count not in (1, 2) or (workers and len(workers) != count):
        raise ValueError("Choose one or two camera inputs.")
    check_cancel(cancel)
    root = Path(root)
    root.mkdir(exist_ok=True, parents=True)
    progress("Sampling camera previews…" if workers else "Preparing demo footage…")
    samples = collect_samples(workers, count, cancel)
    inputs = tuple((s.size, s.fps, s.demo) for s in samples)
    raw_bytes = sum(len(s.frames) * s.frames[0].nbytes for s in samples)
    trials = []
    for profile in profiles:
        check_cancel(cancel)
        progress(profile.codec)
        if shutil.disk_usage(root).free < RESERVE + 2 * raw_bytes:
            raise OSError("Not enough free space for a temporary recording test on this drive.")
        # One temporary session at a time. Never reuse or delete an existing session.
        with tempfile.TemporaryDirectory(dir=root, prefix=".tatami-check-") as folder:
            try:
                trial = measure_format(folder, samples, profile, cancel)
            except Cancelled:
                raise
            except Exception as exc:
                trial = Trial(profile.codec, error=str(exc) or type(exc).__name__)
        trials.append(trial)
    check_cancel(cancel)
    if any(w.finished.is_set() for w in workers):
        raise RuntimeError("A camera disconnected. Reconnect it and run the check again.")
    available = max(0, shutil.disk_usage(root).free - RESERVE)
    return Report(inputs, tuple(trials), available)
