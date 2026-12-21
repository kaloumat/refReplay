"""Persistent, nondestructive clip ranges on the shared session clock."""
from dataclasses import asdict, dataclass, replace
import json
import math
from pathlib import Path
import uuid
from .storage import atomic_json


@dataclass(frozen=True)
class Clip:
    id: str
    name: str
    start: float
    end: float
    angle: int
    requested_start: float
    requested_end: float
    note: str = ""

    def status(self, stores, recording):
        if not 0 <= self.angle < len(stores) or not len(stores[self.angle]):
            return "Unavailable"
        store = stores[self.angle]
        first, last = store.timestamp(0), store.timestamp(len(store)-1)
        if self.end <= self.start or self.start >= last or self.end <= first:
            return "Waiting" if recording and self.end > last else "Unavailable"
        if self.end > last + 1e-8:
            return "Waiting" if recording else "Unavailable"
        return "Ready"


def range_clip(name, start, end, angle, bounds):
    if not all(math.isfinite(v) for v in (start, end)) or end <= start:
        raise ValueError("Out must be after In.")
    lo, hi = max(bounds[0], start), min(bounds[1], end)
    if hi <= lo:
        raise ValueError("The marked range has no available footage.")
    note = "Trimmed to available footage" if lo != start or hi != end else ""
    return Clip(uuid.uuid4().hex, name.strip() or "Clip", lo, hi, angle, start, end, note)


def centered_clip(name, center, duration, angle, bounds, recording):
    if not math.isfinite(center) or not math.isfinite(duration) or duration <= 0:
        raise ValueError("Choose a positive clip duration.")
    start, end = center-duration/2, center+duration/2
    lo = max(bounds[0], start)
    hi = end if recording else min(bounds[1], end)
    if hi <= lo:
        raise ValueError("No footage is available around this point.")
    note = "Trimmed at session boundary" if lo != start or hi != end else ""
    return Clip(uuid.uuid4().hex, name.strip() or "Clip", lo, hi, angle, start, end, note)


class ClipBook:
    def __init__(self, directory, clips=None):
        self.path = Path(directory) / "clips.json"
        self.clips = list(clips or [])

    @classmethod
    def load(cls, directory):
        book = cls(directory)
        if not book.path.exists():
            return book
        data = json.loads(book.path.read_text(encoding="utf-8"))
        if data.get("format_version") != 1 or not isinstance(data.get("clips"), list):
            raise ValueError("Unsupported or corrupt clips.json. Keep it for recovery.")
        ids = set()
        for item in data["clips"]:
            clip = Clip(**item)
            if (not isinstance(clip.id, str) or not clip.id or clip.id in ids
                    or not isinstance(clip.name, str) or not isinstance(clip.note, str)
                    or type(clip.angle) is not int or clip.angle not in (0, 1)
                    or not all(isinstance(v, (float,int)) and math.isfinite(v)
                               for v in (clip.start,clip.end,clip.requested_start,clip.requested_end))
                    or clip.start < 0 or clip.end <= clip.start
                    or clip.requested_end <= clip.requested_start):
                raise ValueError("Invalid saved clip metadata. Keep clips.json for recovery.")
            ids.add(clip.id)
            book.clips.append(clip)
        return book

    def _commit(self, clips):
        atomic_json(self.path, {"format_version": 1, "clips": [asdict(c) for c in clips]})
        self.clips = list(clips)

    def add(self, clip):
        self._commit([*self.clips, clip])

    def remove(self, clip_id):
        self._commit([c for c in self.clips if c.id != clip_id])

    def finalize(self, stores):
        """Trim future requests on stop/reopen; retain unavailable requests visibly."""
        updated = []
        for clip in self.clips:
            if 0 <= clip.angle < len(stores) and len(stores[clip.angle]):
                last = stores[clip.angle].timestamp(len(stores[clip.angle])-1)
                if clip.end > last and last > clip.start:
                    clip = replace(clip, end=last, note="Trimmed: recording ended before requested Out")
            updated.append(clip)
        if updated != self.clips:
            self._commit(updated)
