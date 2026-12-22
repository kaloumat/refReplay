"""Background camera ownership; latest-frame preview slots avoid queue growth."""
from dataclasses import dataclass
from fractions import Fraction
import platform
import shutil
import threading
import time
import av
import cv2
import numpy as np
from .space import WriteMeter

DEMO_ORIGIN = time.monotonic()


def open_camera(index):
    if platform.system() == "Windows":
        return cv2.VideoCapture(index, cv2.CAP_DSHOW)
    if platform.system() == "Linux":
        return cv2.VideoCapture(index, cv2.CAP_V4L2)
    return cv2.VideoCapture(index)


def discover_cameras(limit=10):
    found = []
    for i in range(limit):
        cap = open_camera(i)
        try:
            if cap.isOpened():
                ok, frame = cap.read()
                if ok and frame is not None:
                    found.append((i, f"Camera {i} · {frame.shape[1]} × {frame.shape[0]}"))
        finally:
            cap.release()
    return found


class Job:
    def __init__(self, fn):
        self.done = threading.Event()
        self.result = self.error = None
        def run():
            try:
                self.result = fn()
            except Exception as exc:
                self.error = str(exc)
            finally:
                self.done.set()
        threading.Thread(target=run, daemon=True).start()


@dataclass(frozen=True)
class CaptureSettings:
    width: int = 1280
    height: int = 720
    fps: int = 30
    jpeg_quality: int = 92
    minimum_free_bytes: int = 200 * 1024 * 1024


def encode_large_webp(frame, quality):
    # OpenCV does not expose libwebp's speed/size tradeoff. Use a fast
    # compression level for larger frames, keeping each image independent.
    encoder = av.CodecContext.create("libwebp", "w")
    encoder.height, encoder.width = frame.shape[:2]
    encoder.pix_fmt = "yuv420p"
    encoder.time_base = Fraction(1, 30)
    encoder.options = {"quality": str(quality), "compression_level": "1"}
    packets = encoder.encode(av.VideoFrame.from_ndarray(frame, format="bgr24"))
    if len(packets) != 1:
        raise OSError("WebP frame encoding failed.")
    return bytes(packets[0])


@dataclass(frozen=True)
class RecordingFormat:
    codec: str
    quality: int
    max_edge: int | None = None

    def encode(self, frame):
        if self.max_edge:
            h, w = frame.shape[:2]
            scale = self.max_edge / max(h, w)
            if scale < 1:
                size = (max(1, round(w * scale)), max(1, round(h * scale)))
                frame = cv2.resize(frame, size, interpolation=cv2.INTER_AREA)
        if self.codec == "webp" and self.max_edge != WEBP.max_edge and "libwebp" in av.codecs_available:
            return encode_large_webp(frame, self.quality)
        option = {"jpeg": cv2.IMWRITE_JPEG_QUALITY, "webp": cv2.IMWRITE_WEBP_QUALITY}[self.codec]
        ok, data = cv2.imencode("." + self.codec, frame, [option, self.quality])
        if not ok:
            raise OSError(f"{self.codec} frame encoding failed.")
        return data.tobytes()

    def write(self, store, frame, timestamp):
        store.append(self.encode(frame), timestamp)

    def check_support(self):
        # Some OpenCV distributions omit codecs. Check both directions before
        # creating a session or releasing any previously loaded recording.
        try:
            data = self.encode(np.zeros((16, 16, 3), np.uint8))
            if cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR) is not None:
                return
        except (cv2.error, av.FFmpegError, OSError):
            pass
        raise RuntimeError(f"Cannot record and replay {self.codec} on this system. "
                           "Choose a different recording format in Settings.")


JPEG = RecordingFormat("jpeg", CaptureSettings.jpeg_quality)
WEBP = RecordingFormat("webp", 35, 640)


class CaptureWorker(threading.Thread):
    def __init__(self, source, settings=CaptureSettings()):
        super().__init__(daemon=True)
        self.source, self.settings = source, settings
        self.stop_event = threading.Event()
        self.ready, self.finished = threading.Event(), threading.Event()
        self.error = None
        self.write_failed = False
        self.meter = WriteMeter()
        self._frame_lock, self._record_lock = threading.Lock(), threading.Lock()
        self._latest, self._revision, self._store = None, 0, None
        self._origin, self.measured_fps = 0., 0.

    def snapshot(self):
        with self._frame_lock:
            return self._revision, self._latest

    def start_recording(self, store, origin=None, recording_format=None):
        with self._record_lock:
            if self.finished.is_set() or not self.ready.is_set():
                raise RuntimeError("Camera is not ready.")
            self._format = recording_format or RecordingFormat("jpeg", self.settings.jpeg_quality)
            self.meter = WriteMeter()
            self._store = store
            self._origin = time.monotonic() if origin is None else origin

    def stop_recording(self):
        with self._record_lock:
            self._store = None

    def run(self):
        cap = None
        try:
            if self.source not in ("demo", "demo-2"):
                cap = open_camera(int(self.source))
                if not cap.isOpened():
                    raise RuntimeError("Cannot open camera. Check permissions and other camera apps.")
                for key, val in [(cv2.CAP_PROP_FRAME_WIDTH, self.settings.width),
                                 (cv2.CAP_PROP_FRAME_HEIGHT, self.settings.height),
                                 (cv2.CAP_PROP_FPS, self.settings.fps), (cv2.CAP_PROP_BUFFERSIZE, 1)]:
                    cap.set(key, val)
            fps_count = 0
            fps_start = next_demo = time.monotonic()
            while not self.stop_event.is_set():
                if cap is None:
                    self.stop_event.wait(max(0., next_demo-time.monotonic()))
                    if self.stop_event.is_set():
                        break
                    frame = demo_frame(int((time.monotonic()-DEMO_ORIGIN)*30), 2 if self.source == "demo-2" else 1)
                    next_demo = max(next_demo+1/self.settings.fps, time.monotonic())
                else:
                    ok, frame = cap.read()
                    if not ok or frame is None:
                        raise RuntimeError("Camera stopped delivering frames.")
                acquired = time.monotonic()
                with self._record_lock:
                    if self._store is not None and acquired >= self._origin:
                        try:
                            reading = self.meter.reading
                            if reading is None or acquired - reading.timestamp >= 1:
                                free = shutil.disk_usage(self._store.path.parent).free
                                if free < self.settings.minimum_free_bytes:
                                    raise OSError("Less than 200 MiB free; recording stopped.")
                                self.meter.sample(acquired, self._store.written_bytes(), free)
                            self._format.write(self._store, frame, acquired-self._origin)
                        except Exception:
                            # A failed write can leave a partial record. Never resume this writer.
                            self.write_failed = True
                            raise
                with self._frame_lock:
                    self._latest, self._revision = frame, self._revision+1
                self.ready.set()
                fps_count += 1
                if acquired-fps_start >= 1:
                    self.measured_fps = fps_count/(acquired-fps_start)
                    fps_start, fps_count = acquired, 0
        except Exception as exc:
            self.error = str(exc)
        finally:
            try:
                if cap is not None:
                    cap.release()
            finally:
                self.finished.set()


def demo_frame(index, angle=1):
    image = np.full((720,1280,3), (32,27,21), np.uint8)
    cv2.rectangle(image, (100,130), (1180,650), (60,140,155), -1)
    cv2.rectangle(image, (220,190), (1060,590), (130,178,168), -1)
    x = int(640+260*np.sin(index/55))
    if angle == 2:
        x = 1280-x
    cv2.circle(image, (x-65,360), 45, (235,235,235), -1)
    cv2.circle(image, (x+65,390), 45, (220,100,30), -1)
    cv2.putText(image, f"DEMO ANGLE {angle} / SYNTHETIC FOOTAGE", (100,65), cv2.FONT_HERSHEY_SIMPLEX, 1, (230,240,245), 2)
    cv2.putText(image, f"SOURCE FRAME {index:06d}", (100,110), cv2.FONT_HERSHEY_SIMPLEX, .75, (190,210,215), 2)
    return image
