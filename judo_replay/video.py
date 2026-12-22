"""Full-resolution H.264 in FLV, with one immediately readable tag per frame."""
from contextlib import ExitStack
from dataclasses import dataclass, replace
from fractions import Fraction
import io
import math

import av
import numpy as np


HARDWARE_ENCODERS = {
    "h264_nvenc": "NVIDIA NVENC",
    "h264_qsv": "Intel Quick Sync",
    "h264_amf": "AMD AMF",
}
ENCODERS = {"auto": "Automatic (GPU first)", **HARDWARE_ENCODERS, "libx264": "CPU · x264"}


@dataclass(frozen=True)
class VideoFormat:
    codec: str
    crf: int
    container: str = "flv"
    encoder: str = "libx264"

    def check_support(self):
        try:
            probe_encoders(self, [(32, 32)])
        except Exception as exc:
            raise RuntimeError("H.264 recording or playback unavailable. Check your PyAV "
                               "installation or choose another format in Settings.") from exc

    def write(self, store, frame, timestamp):
        store.append(frame, timestamp)


H264 = VideoFormat("h264", 17)
LOSSLESS = VideoFormat("h264rgb", 0, encoder="libx264rgb")
VIDEO_FORMATS = {fmt.codec: fmt for fmt in (H264, LOSSLESS)}
KEYFRAME_INTERVAL = 15


def probe_encoders(profile, sizes):
    """Keep all camera encoders open together to catch device session limits."""
    with ExitStack() as stack:
        for width, height in sizes:
            data = stack.enter_context(io.BytesIO())
            writer = VideoWriter(data, profile)
            stack.callback(writer.finish)
            image = np.zeros((height, width, 3), np.uint8)
            for timestamp in (.021, .055):
                writer.append(image, timestamp)
            # Test the same live FLV index and low-latency decoder used by replay,
            # before flushing the encoder or letting it write a trailer.
            end = data.tell()
            config, first, second = flv_tags(data, 0, end)
            if not first[3] or (first[0], second[0]) != (.021, .055):
                raise ValueError("Encoder changed the replay timestamps.")
            reader = VideoReader(data, [(first[1], first[2], 0), (second[1], second[2], 0)], config)
            if reader.read(1).shape != image.shape:
                raise ValueError("Encoder changed the camera resolution.")
            data.seek(end)


def prepare_recording(profile, sizes):
    """Select one concrete encoder for the whole session, before creating files."""
    if profile.codec == H264.codec and profile.encoder != H264.encoder:
        candidates = HARDWARE_ENCODERS if profile.encoder == "auto" else (profile.encoder,)
        if all(w % 2 == h % 2 == 0 for w, h in sizes):
            for name in candidates:
                if name not in HARDWARE_ENCODERS:
                    continue
                candidate = replace(H264, encoder=name)
                try:
                    probe_encoders(candidate, sizes)
                except (av.FFmpegError, OSError, RuntimeError, ValueError):
                    # A compiled-in codec does not imply a compatible driver,
                    # enough GPU sessions or support for zero-delay encoding.
                    continue
                return candidate
        profile = H264
    profile.check_support()
    return profile


def encoder_options(profile):
    quality = str(profile.crf)
    if profile.encoder == "h264_nvenc":
        return {"preset": "p4", "tune": "ull", "rc": "constqp", "qp": quality,
                "zerolatency": "1", "delay": "0", "rc-lookahead": "0"}
    if profile.encoder == "h264_qsv":
        return {"preset": "veryfast", "async_depth": "1", "look_ahead": "0",
                "global_quality": quality}
    if profile.encoder == "h264_amf":
        return {"usage": "ultralowlatency", "quality": "balanced", "rc": "cqp",
                "qp_i": quality, "qp_p": quality, "async_depth": "1"}
    # A faster CPU preset trades compression efficiency for throughput on noisy RGB.
    return {"preset": "ultrafast" if profile == LOSSLESS else "veryfast",
            "tune": "zerolatency", "crf": quality}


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
        with ExitStack() as cleanup:
            container = av.open(self.file, "w", format="flv", options={"flush_packets": "1"})
            cleanup.callback(container.close)
            stream = container.add_stream(self.profile.encoder, rate=30)
            self._configure(stream, width, height, rgb)
            container.start_encoding()
            self.container, self.stream = container, stream
            cleanup.pop_all()

    def _configure(self, stream, width, height, rgb):
        stream.width, stream.height = width, height
        if self.profile.encoder in HARDWARE_ENCODERS:
            stream.pix_fmt = "nv12"
        else:
            # 4:2:0 needs even dimensions. Never silently crop an odd-sized camera.
            stream.pix_fmt = "bgr24" if rgb else ("yuv444p" if width % 2 or height % 2 else "yuv420p")
            stream.codec_context.thread_count = 2
        stream.time_base = stream.codec_context.time_base = Fraction(1, 1000)
        stream.codec_context.max_b_frames = 0
        stream.gop_size = KEYFRAME_INTERVAL
        stream.options = encoder_options(self.profile)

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
