"""Full-resolution H.264 in FLV, with one immediately readable tag per frame."""
from dataclasses import dataclass
from fractions import Fraction
import io
import math

import av
import numpy as np


@dataclass(frozen=True)
class VideoFormat:
    codec: str
    crf: int
    container: str = "flv"

    def check_support(self):
        try:
            with io.BytesIO() as data:
                writer = VideoWriter(data, self)
                writer.append(np.zeros((32, 32, 3), np.uint8), 0)
                writer.finish()
                data.seek(0)
                with av.open(data, format="flv") as video:
                    next(video.decode(video=0))
        except Exception as exc:
            raise RuntimeError("H.264 recording or playback unavailable. Check your PyAV "
                               "installation or choose another format in Settings.") from exc

    def write(self, store, frame, timestamp):
        store.append(frame, timestamp)


H264 = VideoFormat("h264", 17)
LOSSLESS = VideoFormat("h264rgb", 0)
VIDEO_FORMATS = {fmt.codec: fmt for fmt in (H264, LOSSLESS)}
KEYFRAME_INTERVAL = 15


class VideoWriter:
    """Single camera worker owns the encoder until recording stops."""

    def __init__(self, file, profile):
        self.file = file
        self.profile = profile
        self.container = None
        self.last_ms = -1
        self.last_timestamp = 0.

    def _start(self, width, height):
        rgb = self.profile == LOSSLESS
        self.container = av.open(self.file, "w", format="flv", options={"flush_packets": "1"})
        stream = self.container.add_stream("libx264rgb" if rgb else "libx264", rate=30)
        self.stream = stream
        stream.width, stream.height = width, height
        # 4:2:0 needs even dimensions. Never silently crop an odd-sized camera.
        stream.pix_fmt = "bgr24" if rgb else ("yuv444p" if width % 2 or height % 2 else "yuv420p")
        stream.time_base = stream.codec_context.time_base = Fraction(1, 1000)
        stream.codec_context.max_b_frames = 0
        stream.codec_context.thread_count = 2
        stream.gop_size = KEYFRAME_INTERVAL
        # RGB lossless can be CPU-bound on noisy inputs. A faster preset
        # trades some compression efficiency for throughput without changing pixels.
        stream.options = {"preset": "ultrafast" if rgb else "veryfast",
                          "tune": "zerolatency", "crf": str(self.profile.crf)}
        self.container.start_encoding()

    def append(self, frame, timestamp):
        if not math.isfinite(timestamp) or timestamp < self.last_timestamp:
            raise ValueError("Invalid video timestamp.")
        height, width = frame.shape[:2]
        if self.container is None:
            self._start(width, height)
        elif (width, height) != (self.stream.width, self.stream.height):
            raise ValueError("Camera resolution changed. Start a new H.264 recording.")
        image = av.VideoFrame.from_ndarray(frame, format="bgr24")
        # FLV timestamps are milliseconds on the shared session clock.
        image.pts = max(self.last_ms + 1, round(timestamp * 1000))
        packets = self.stream.encode(image)
        if len(packets) != 1 or packets[0].pts != packets[0].dts:
            raise OSError("H.264 encoder did not produce an immediate replay frame.")
        if packets[0].size >= 0xFFFFFF - 1024:
            raise OSError("Frame exceeds the FLV size limit. Reduce the input resolution.")
        self.container.mux(packets[0])
        self.last_ms = image.pts
        self.last_timestamp = timestamp

    def finish(self):
        if self.container is not None:
            try:
                if self.stream.encode(None):
                    raise OSError("Unexpected delayed H.264 frames.")
            finally:
                self.container.close()


def flv_tags(source, start, end):
    """Scan our video-only FLV files without decoding or copying the payloads.

    Yield the AVC decoder configuration and then the position of each complete
    video packet. The same scanner indexes a live append or a reopened session.
    """
    if start == 0:
        source.seek(0)
        if source.read(13) != b"FLV\x01\x01\x00\x00\x00\x09\x00\x00\x00\x00":
            raise ValueError("Invalid FLV video header.")
        start = 13
    while start < end:
        source.seek(start)
        header = source.read(11)
        if len(header) != 11:
            raise EOFError
        size = int.from_bytes(header[1:4], "big")
        following = start + 11 + size + 4
        if following > end:
            raise EOFError
        tag = None
        if header[0] == 9:  # Video. Skip the muxer's metadata tags.
            video = source.read(5)
            if size < 5 or len(video) != 5 or video[0] not in (0x17, 0x27) or video[2:] != b"\0\0\0":
                raise ValueError("Expected H.264 without frame reordering.")
            if video[1] == 0:  # AVC sequence header
                tag = source.read(size - 5)
            elif video[1] == 1 and size > 5:
                ms = (header[7] << 24) | int.from_bytes(header[4:7], "big")
                tag = (ms / 1000, start + 16, size - 5, video[0] == 0x17)
            elif video[1] != 2:  # End of sequence
                raise ValueError("Invalid H.264 video tag.")
        elif header[0] != 18:
            raise ValueError("Unexpected FLV tag type.")
        # Skip the compressed bytes and verify PreviousTagSize before exposing
        # this frame to readers. This keeps reopening a long track a forward scan.
        source.seek(following - 4)
        if int.from_bytes(source.read(4), "big") != 11 + size:
            raise ValueError(f"Corrupt FLV tag at byte {start}.")
        if tag is not None:
            yield tag
        start = following


class VideoReader:
    """Independent decode cursor per replay view or export job."""

    def __init__(self, source, entries, config):
        self.source, self.entries, self.config = source, entries, config
        self.next_index = -1

    def read(self, index):
        if not 0 <= index < len(self.entries):
            raise IndexError("No such H.264 frame.")
        key = self.entries[index][2]
        if not key <= self.next_index <= index:
            self.decoder = av.CodecContext.create("h264", "r")
            self.decoder.extradata = self.config
            self.decoder.thread_count = 1
            self.next_index = key
        try:
            while self.next_index <= index:
                offset, size, _ = self.entries[self.next_index]
                self.source.seek(offset)
                data = self.source.read(size)
                if len(data) != size:
                    raise OSError("Incomplete H.264 packet.")
                frames = self.decoder.decode(av.Packet(data))
                if len(frames) != 1 or frames[0].is_corrupt:
                    raise ValueError("Corrupt H.264 frame.")
                self.next_index += 1
            return frames[0].to_ndarray(format="bgr24")
        except Exception:
            self.next_index = -1
            raise
