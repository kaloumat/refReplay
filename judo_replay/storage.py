"""Live, indexed replay tracks. Version 1 stores images, version 2 stores H.264 video."""
from bisect import bisect_right
from dataclasses import replace
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import struct
import threading
import uuid

import cv2
import numpy as np

from .cameras import clean_name
from .video import H264, HARDWARE_ENCODERS, VIDEO_FORMATS, VideoReader, VideoWriter, flv_tags

MAGIC = b"JUDORPL1"
HEADER = struct.Struct("<dI")
MAX_FRAME_BYTES = 64 * 1024 * 1024


def in_camera_gap(times, gaps, index, stamp):
    """The nearest frame can be on either side of a camera outage."""
    if not gaps or not times:
        return False
    right = index + 1 if stamp > times[index] else index
    return (right in gaps and stamp > times[right-1]
            and (right == len(times) or stamp < times[right]))


def has_footage(tracks, start, end):
    """Whether all requested tracks recorded a common part of this time range."""
    if not tracks:
        return False
    for track in tracks:
        if not len(track):
            return False
        start = max(start, track.timestamp(0))
        end = min(end, track.timestamp(-1))
    # Jump over camera outages without copying or scanning the frame index.
    while start < end:
        for track in tracks:
            if track.gaps:
                following = track.index_at(start) + 1
                if following in track.gaps:
                    start = track.timestamp(following)
                    break
        else:
            return True
    return False


class IndexedTrack:
    avc_config = None
    camera_name = ""

    def __init__(self, path: Path, writable=False):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._entries = []
        self._times = []
        self.gaps = frozenset()
        self.recovered_tail = False
        self._writer = None
        self._reader = None
        try:
            if writable:
                self._writer = self.path.open("xb", buffering=0)
            self._reader = self.path.open("rb", buffering=0)
            self._initialize(writable)
        except Exception:
            self.close()
            raise

    def __len__(self):
        with self._lock:
            return len(self._entries)

    def written_bytes(self):
        """Called only by the active writer, including on Windows with the file open."""
        return self._writer.tell()

    def timestamp(self, index):
        with self._lock:
            return self._times[index]

    def index_at(self, timestamp):
        with self._lock:
            return max(0, min(len(self._times) - 1, bisect_right(self._times, timestamp) - 1))

    def nearest_index(self, timestamp):
        with self._lock:
            before = self.index_at(timestamp)
            after = min(before + 1, len(self._times) - 1)
            if self._times and abs(self._times[after] - timestamp) < abs(self._times[before] - timestamp):
                return after
            return before

    def snapshot(self):
        """Stable read-only index for an exporter; no images copied into RAM."""
        with self._lock:
            return tuple(self._times), tuple(self._entries)

    def in_gap(self, index, stamp):
        with self._lock:
            return in_camera_gap(self._times, self.gaps, index, stamp)

    def mark_disconnect(self, angle):
        # Called after detaching the failed input. The next frame, if any,
        # starts a new continuous interval on the original session clock.
        boundary = len(self)
        if not boundary or boundary in self.gaps:
            return
        self.gaps = self.gaps | {boundary}
        path = self.path.parent / "session.json"
        manifest = json.loads(path.read_text(encoding="utf-8"))
        manifest["tracks"][angle]["gaps_before"] = sorted(self.gaps)
        atomic_json(path, manifest)

    def finish(self):
        with self._lock:
            if self._writer is not None:
                writer, self._writer = self._writer, None
                try:
                    writer.flush()
                    os.fsync(writer.fileno())
                finally:
                    writer.close()

    def close(self):
        try:
            self.finish()
        finally:
            if self._reader is not None:
                self._reader.close()


class FrameStore(IndexedTrack):
    def _initialize(self, writable):
        if writable:
            self._writer.write(MAGIC)
        if self._reader.read(len(MAGIC)) != MAGIC:
            raise ValueError("This is not a supported replay track.")
        if not writable:
            self._scan()

    def _scan(self):
        size, offset = self.path.stat().st_size, len(MAGIC)
        while offset < size:
            self._reader.seek(offset)
            header = self._reader.read(HEADER.size)
            if len(header) < HEADER.size:
                self.recovered_tail = True
                break
            timestamp, length = HEADER.unpack(header)
            if (not math.isfinite(timestamp) or timestamp < 0
                    or (self._times and timestamp < self._times[-1])
                    or not 0 < length <= MAX_FRAME_BYTES):
                raise ValueError(f"Corrupt frame header at byte {offset}.")
            start = offset + HEADER.size
            if start + length > size:
                self.recovered_tail = True
                break
            self._entries.append((start, length))
            self._times.append(timestamp)
            offset = start + length

    def append(self, image: bytes, timestamp: float):
        with self._lock:
            if self._writer is None:
                raise RuntimeError("Recording is closed.")
            if (not math.isfinite(timestamp) or timestamp < 0
                    or (self._times and timestamp < self._times[-1])):
                raise ValueError("Frame timestamps must be finite and nondecreasing.")
            if not 0 < len(image) <= MAX_FRAME_BYTES:
                raise ValueError("Invalid encoded frame size.")
            offset = self._writer.tell()
            payload = HEADER.pack(timestamp, len(image)) + image
            if self._writer.write(payload) != len(payload):
                raise OSError("Incomplete frame write; recording stopped.")
            self._entries.append((offset + HEADER.size, len(image)))
            self._times.append(timestamp)

    def read(self, index):
        with self._lock:
            offset, length = self._entries[index]
            self._reader.seek(offset)
            data = self._reader.read(length)
            if len(data) != length:
                raise OSError("Could not read the complete frame.")
            return data

    def read_frame(self, index):
        frame = cv2.imdecode(np.frombuffer(self.read(index), np.uint8), cv2.IMREAD_COLOR)
        if frame is None:
            raise ValueError("Frame image is corrupt.")
        return frame


class VideoStore(IndexedTrack):
    def __init__(self, path, profile=None):
        self.profile = profile
        self._encoder = self._decoder = self._index_reader = None
        super().__init__(path, writable=profile is not None)

    def _initialize(self, writable):
        if writable:
            self._encoder = VideoWriter(self._writer, self.profile)
            # Reading an index must never move the replay decoder's file cursor.
            self._index_reader = self.path.open("rb", buffering=0)
        else:
            size = self.path.stat().st_size
            if size:
                try:
                    self._index(self._reader, 0, size)
                except EOFError:
                    self.recovered_tail = True

    def _index(self, source, start, end):
        for tag in flv_tags(source, start, end):
            if isinstance(tag, bytes):
                if self.avc_config is not None or len(tag) < 7 or tag[0] != 1:
                    raise ValueError("Invalid H.264 configuration.")
                self.avc_config = tag
                continue
            stamp, offset, length, keyframe = tag
            if self.avc_config is None or (not self._entries and not keyframe):
                raise ValueError("Missing H.264 configuration or keyframe.")
            if self._times and stamp < self._times[-1]:
                raise ValueError("Out-of-order H.264 timestamps.")
            key = len(self._entries) if keyframe else self._entries[-1][2]
            self._entries.append((offset, length, key))
            self._times.append(stamp)

    def append(self, frame, timestamp):
        # The camera worker serializes appends and detaches before finish().
        if self._writer is None:
            raise RuntimeError("Recording is closed.")
        start = self._writer.tell()
        self._encoder.append(frame, timestamp)
        with self._lock:
            count = len(self._entries)
            try:
                self._index(self._index_reader, start, self._writer.tell())
            except EOFError as exc:
                raise OSError("Incomplete FLV frame write.") from exc
            if len(self._entries) != count + 1:
                raise OSError("FLV frame was not written.")

    def read_frame(self, index):
        if self._decoder is None:
            self._decoder = VideoReader(self._reader, self._entries, self.avc_config)
        return self._decoder.read(index)

    def finish(self):
        try:
            if self._encoder is not None:
                encoder, self._encoder = self._encoder, None
                encoder.finish()
        except Exception as exc:
            raise OSError(f"Could not finalize H.264: {exc}") from exc
        finally:
            if self._index_reader is not None:
                self._index_reader.close()
            super().finish()


def create_session_tracks(root, sources, *, recording=None, camera_names=None):
    if not 1 <= len(sources) <= 2:
        raise ValueError("A session needs one or two cameras.")
    if camera_names is not None and len(camera_names) != len(sources):
        raise ValueError("Each camera must have a matching name.")
    names = [clean_name(name) for name in camera_names] if camera_names else [""] * len(sources)
    profile = VIDEO_FORMATS.get(recording["codec"]) if recording else None
    if profile and recording.get("encoder", profile.encoder) != profile.encoder:
        if profile != H264 or recording["encoder"] not in HARDWARE_ENCODERS:
            raise ValueError("Unsupported recording encoder.")
        profile = replace(profile, encoder=recording["encoder"])
    now = datetime.now(timezone.utc)
    directory = Path(root) / (now.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6])
    directory.mkdir(parents=True)
    extension = "flv" if profile else "jfr"
    manifest = {"format_version": 2 if profile else 1, "created_utc": now.isoformat(),
                "clock": "seconds since recording start; monotonic acquisition timestamps",
                "tracks": [{"id": f"camera-{i}", "name": names[i-1] or f"Angle {i}", "source": source,
                            "file": f"camera-{i}.{extension}"} for i, source in enumerate(sources, 1)]}
    if recording is not None:
        manifest["recording"] = recording
    stores = []
    try:
        for track in manifest["tracks"]:
            path = directory / track["file"]
            stores.append(VideoStore(path, profile) if profile else FrameStore(path, writable=True))
            stores[-1].camera_name = track["name"]
        atomic_json(directory / "session.json", manifest)
        return directory, stores
    except Exception:
        for store in stores:
            store.close()
        raise


def open_session_tracks(directory):
    directory = Path(directory).resolve()
    manifest = json.loads((directory / "session.json").read_text(encoding="utf-8"))
    version = manifest.get("format_version")
    if version not in (1, 2):
        raise ValueError("Unsupported session version.")
    if version == 2:
        recording = manifest.get("recording")
        if (not isinstance(recording, dict) or recording.get("container") != "flv"
                or recording.get("codec") not in tuple(VIDEO_FORMATS)):
            raise ValueError("Unsupported video format.")
    tracks = manifest.get("tracks", [])
    if not isinstance(tracks, list) or not 1 <= len(tracks) <= 2:
        raise ValueError("A session must contain one or two tracks.")
    stores, paths = [], set()
    try:
        for item in tracks:
            track = (directory / item["file"]).resolve()
            if track.parent != directory:
                raise ValueError("Track must be inside the session directory.")
            if track in paths:
                raise ValueError("Each angle must have a separate track file.")
            paths.add(track)
            stores.append(VideoStore(track) if version == 2 else FrameStore(track))
            stores[-1].camera_name = clean_name(item.get("name")) or f"Angle {len(stores)}"
            gaps = item.get("gaps_before", [])
            if not isinstance(gaps, list) or any(type(i) is not int or i <= 0 for i in gaps):
                raise ValueError("Invalid camera gap metadata.")
            stores[-1].gaps = frozenset(i for i in gaps if i <= len(stores[-1]))
        return stores
    except Exception:
        for store in stores:
            store.close()
        raise


def create_session(root, source):
    path, stores = create_session_tracks(root, [source])
    return path, stores[0]


def open_session(directory):
    stores = open_session_tracks(directory)
    for store in stores[1:]:
        store.close()
    return stores[0]


def atomic_json(path, value):
    path = Path(path)
    temp = path.with_name("." + path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with temp.open("x", encoding="utf-8") as f:
            json.dump(value, f, indent=2, allow_nan=False)
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
