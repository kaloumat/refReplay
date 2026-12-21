"""Append-only encoded image tracks, readable during recording; v1 session compatibility."""
from bisect import bisect_right
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import struct
import threading
import uuid

MAGIC = b"JUDORPL1"
HEADER = struct.Struct("<dI")
MAX_FRAME_BYTES = 64 * 1024 * 1024


class FrameStore:
    def __init__(self, path: Path, writable=False):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._entries = []
        self._times = []
        self.recovered_tail = False
        self._writer = None
        self._reader = None
        try:
            if writable:
                self._writer = self.path.open("xb", buffering=0)
                self._writer.write(MAGIC)
            self._reader = self.path.open("rb", buffering=0)
            if self._reader.read(len(MAGIC)) != MAGIC:
                raise ValueError("This is not a supported replay track.")
            if not writable:
                self._scan()
        except Exception:
            self.close()
            raise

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

    def __len__(self):
        with self._lock:
            return len(self._entries)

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

    def read(self, index):
        with self._lock:
            offset, length = self._entries[index]
            self._reader.seek(offset)
            data = self._reader.read(length)
            if len(data) != length:
                raise OSError("Could not read the complete frame.")
            return data

    def snapshot(self):
        """Stable read-only index for an exporter; no images copied into RAM."""
        with self._lock:
            return tuple(self._times), tuple(self._entries)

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


def create_session_tracks(root, sources, *, recording=None):
    if not 1 <= len(sources) <= 2:
        raise ValueError("A session needs one or two cameras.")
    now = datetime.now(timezone.utc)
    directory = Path(root) / (now.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6])
    directory.mkdir(parents=True)
    manifest = {"format_version": 1, "created_utc": now.isoformat(),
                "clock": "seconds since recording start; monotonic acquisition timestamps",
                "tracks": [{"id": f"camera-{i}", "name": f"Angle {i}", "source": source,
                            "file": f"camera-{i}.jfr"} for i, source in enumerate(sources, 1)]}
    if recording is not None:
        # Informational only: existing v1 readers auto-detect each image.
        manifest["recording"] = recording
    stores = []
    try:
        for track in manifest["tracks"]:
            stores.append(FrameStore(directory / track["file"], writable=True))
        atomic_json(directory / "session.json", manifest)
        return directory, stores
    except Exception:
        for store in stores:
            store.close()
        raise


def open_session_tracks(directory):
    directory = Path(directory).resolve()
    manifest = json.loads((directory / "session.json").read_text(encoding="utf-8"))
    if manifest.get("format_version") != 1:
        raise ValueError("Unsupported session version.")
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
            stores.append(FrameStore(track))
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
