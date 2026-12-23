"""Background constant-frame-rate video export with a stable per-track snapshot."""
from bisect import bisect_left
from dataclasses import asdict, dataclass
from functools import partial
import json
import math
import os
from pathlib import Path
import re
import threading
import uuid
import cv2
import numpy as np

from .storage import in_camera_gap
from .video import VideoReader


class ExportCancelled(Exception):
    pass


@dataclass(frozen=True)
class TrackSnapshot:
    path: Path
    times: tuple
    entries: tuple
    angle: int
    avc_config: bytes | None = None
    gaps: frozenset = frozenset()
    camera_name: str = ""

    @classmethod
    def capture(cls, store, angle):
        times, entries = store.snapshot()
        return cls(store.path, times, entries, angle, store.avc_config, store.gaps, store.camera_name)


def nearest(times, stamp):
    i = bisect_left(times, stamp)
    if i == 0:
        return 0
    if i == len(times):
        return i-1
    return i if times[i]-stamp < stamp-times[i-1] else i-1


def sample_times(start, end, fps):
    if not all(math.isfinite(x) for x in (start,end,fps)) or fps <= 0 or end <= start:
        raise ValueError("Invalid export range or frame rate.")
    # End-exclusive sampling; duration differs by less than one output frame.
    count = max(1, math.ceil((end-start)*fps-1e-9))
    for i in range(count):
        yield start+i/fps


def read_frame(source, entries, index):
    offset, length = entries[index]
    source.seek(offset)
    data = source.read(length)
    if len(data) != length:
        raise OSError("Incomplete source frame during export.")
    frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    if frame is None:
        raise ValueError("A source frame is corrupt; export stopped.")
    return frame


def fit_frame(frame, size):
    width, height = size
    h, w = frame.shape[:2]
    if (w,h) == size:
        return frame
    scale = min(width/w, height/h)
    rw, rh = max(1, round(w*scale)), max(1, round(h*scale))
    scaled = cv2.resize(frame, (rw,rh))
    output = np.zeros((height,width,3), np.uint8)
    x,y = (width-rw)//2, (height-rh)//2
    output[y:y+rh,x:x+rw] = scaled
    return output


def publish(temp, target):
    # Reserve exclusively, then replace our own placeholder: never overwrite an
    # existing export, including when a caller picks the same path concurrently.
    fd = os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
    os.close(fd)
    try:
        os.replace(temp, target)
    except Exception:
        Path(target).unlink(missing_ok=True)
        raise


class ExportJob(threading.Thread):
    def __init__(self, clip, tracks, directory, fps=30, container="mp4"):
        super().__init__(daemon=True)
        if container not in ("mp4","avi"):
            raise ValueError("Choose MP4 or AVI.")
        if not math.isfinite(fps) or not 1 <= fps <= 120:
            raise ValueError("Export frame rate must be between 1 and 120 fps.")
        self.clip, self.tracks = clip, list(tracks)
        self.directory, self.fps, self.container = Path(directory), fps, container
        self.cancel = threading.Event()
        self.done = threading.Event()
        self.progress = 0
        self.error = None
        self.cancelled = False
        self.outputs, self.details = [], []

    def check_cancel(self):
        if self.cancel.is_set():
            raise ExportCancelled()

    def run(self):
        staged, published = [], []
        try:
            if not self.tracks:
                raise ValueError("No export angles selected.")
            self.directory.mkdir(parents=True, exist_ok=True)
            slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", self.clip.name).strip("-")[:60] or "clip"
            token = uuid.uuid4().hex[:12]
            for n, track in enumerate(self.tracks):
                self.check_cancel()
                if not track.times:
                    raise ValueError(f"Angle {track.angle+1} has no recorded frames.")
                start, end = max(self.clip.start, track.times[0]), min(self.clip.end, track.times[-1])
                if end <= start:
                    raise ValueError(f"Angle {track.angle+1} has no footage in this clip range.")
                camera = re.sub(r"[^\w-]+", "-", track.camera_name)[:32].strip("-")
                suffix = f"-{camera}" if camera and track.camera_name != f"Angle {track.angle+1}" else ""
                target = self.directory / f"{slug}-{token}{suffix}-angle-{track.angle+1}.{self.container}"
                temp = target.with_name("."+target.stem+".part"+target.suffix)
                staged.append((temp,target))
                count = max(1, math.ceil((end-start)*self.fps-1e-9))
                writer = None
                with track.path.open("rb") as source:
                    if track.avc_config is not None:
                        read = VideoReader(source, track.entries, track.avc_config).read
                    else:
                        read = partial(read_frame, source, track.entries)

                    cached_index = nearest(track.times, start)
                    first = read(cached_index)
                    height,width = first.shape[:2]
                    size = (width+width%2, height+height%2)
                    try:
                        fourcc = cv2.VideoWriter_fourcc(*("mp4v" if self.container == "mp4" else "MJPG"))
                        writer = cv2.VideoWriter(str(temp), fourcc, self.fps, size)
                        if not writer.isOpened():
                            raise OSError(f"Cannot open {self.container.upper()} encoder. Try AVI / MJPEG or check output permissions.")
                        cached_frame = fit_frame(first, size)
                        offline = None
                        for i, stamp in enumerate(sample_times(start,end,self.fps)):
                            self.check_cancel()
                            index = nearest(track.times,stamp)
                            if index != cached_index:
                                cached_frame = fit_frame(read(index), size)
                                cached_index = index
                            if in_camera_gap(track.times, track.gaps, index, stamp):
                                if offline is None:
                                    offline = np.zeros_like(cached_frame)
                                    cv2.putText(offline, f"Angle {track.angle+1} offline", (width//10, height//2),
                                                cv2.FONT_HERSHEY_SIMPLEX, width/360, (220,220,220), max(1,width//450))
                                writer.write(offline)
                            else:
                                writer.write(cached_frame)
                            self.progress = round(90*(n+(i+1)/count)/len(self.tracks))
                    finally:
                        if writer is not None:
                            writer.release()
                # VideoWriter.write has no success return. Decode the complete
                # staged result before publishing so silent encoder failures surface.
                check = cv2.VideoCapture(str(temp))
                decoded = 0
                try:
                    if not check.isOpened():
                        raise OSError("Exported video could not be reopened.")
                    while True:
                        self.check_cancel()
                        ok, frame = check.read()
                        if not ok:
                            break
                        if frame.shape[1::-1] != size:
                            raise OSError("Exported video has the wrong dimensions.")
                        decoded += 1
                finally:
                    check.release()
                if decoded != count:
                    raise OSError(f"Video verification failed: {decoded} of {count} frames decoded.")
                self.details.append({"file": target.name, "angle": track.angle+1,
                    "camera_name": track.camera_name or f"Angle {track.angle+1}",
                    "source_track": track.path.name, "start": start, "end": end,
                    "fps": self.fps, "frames": count, "duration": count/self.fps,
                    "trimmed": start != self.clip.start or end != self.clip.end})
            self.check_cancel()
            metadata = self.directory / f"{slug}-{token}.json"
            metadata_temp = metadata.with_name("."+metadata.name+".part")
            staged.append((metadata_temp, metadata))
            metadata_temp.write_text(json.dumps({"format_version":1,"clip":asdict(self.clip),
                "sampling":"nearest captured timestamp; constant output fps; no audio",
                "exports":self.details}, indent=2), encoding="utf-8")
            for temp,target in staged:
                self.check_cancel()
                publish(temp,target)
                published.append(target)
            self.outputs = [target for target in published if target.suffix in (".mp4",".avi")]
            self.progress = 100
        except ExportCancelled:
            self.cancelled = True
        except Exception as exc:
            self.error = str(exc)
        finally:
            cleanup = [temp for temp,_ in staged]
            if self.error or self.cancelled:
                cleanup.extend(published)
            failures = []
            for path in cleanup:
                try:
                    path.unlink(missing_ok=True)
                except OSError as exc:
                    failures.append(f"{path.name}: {exc}")
            if failures:
                self.error = (self.error+"; " if self.error else "")+"Could not remove unfinished files: "+"; ".join(failures)
            self.done.set()
