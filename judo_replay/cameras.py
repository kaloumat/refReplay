"""Names for camera inputs. Capture and playback still use numeric indices."""
from dataclasses import dataclass
import hashlib
import logging
from pathlib import Path
import platform

import cv2


def clean_name(value):
    """Keep labels from devices, settings and saved sessions on one line."""
    if not isinstance(value, str):
        return ""
    return " ".join(value.replace("\x00", "").split())[:64].strip()


def camera_backend():
    return {"Windows": cv2.CAP_DSHOW, "Linux": cv2.CAP_V4L2,
            "Darwin": cv2.CAP_AVFOUNDATION}.get(platform.system(), cv2.CAP_ANY)


@dataclass(frozen=True)
class Camera:
    source: int | str
    name: str
    identity: str = ""

    @property
    def settings_key(self):
        # The raw device path can contain serial numbers and settings separators.
        if self.identity:
            digest = hashlib.sha256(self.identity.encode("utf-8")).hexdigest()
            return f"cameraNames/device-{digest}"
        return f"cameraNames/source-{self.source}"

    def alias(self, settings):
        return clean_name(settings.value(self.settings_key, ""))

    def save_alias(self, settings, value):
        alias = clean_name(value)
        if alias:
            settings.setValue(self.settings_key, alias)
        else:
            settings.remove(self.settings_key)
        settings.sync()


def linux_device_ids():
    # /dev/videoN can be reassigned. Prefer a serial-based link, falling back
    # to the physical port when a driver doesn't expose a serial number.
    links = {}
    for folder in ("by-id", "by-path"):
        for link in Path("/dev/v4l", folder).glob("*"):
            links.setdefault(str(link.resolve()), str(link))
    return links


def camera_devices():
    """Look up names on the same backend OpenCV uses to open the cameras."""
    backend = camera_backend()
    if backend == cv2.CAP_ANY:
        return {}
    devices = {}
    try:
        from cv2_enumerate_cameras import enumerate_cameras

        links = linux_device_ids() if backend == cv2.CAP_V4L2 else {}
        for device in enumerate_cameras(backend):
            name = clean_name(device.name) or f"Camera {device.index}"
            identity = device.path or ""
            if backend == cv2.CAP_V4L2:
                identity = links.get(identity, "")
            elif backend == cv2.CAP_DSHOW:
                identity = identity.casefold()
            devices[device.index] = Camera(device.index, name, identity)
    except Exception:
        # A missing optional driver or a failed name query must not block capture.
        logging.getLogger(__name__).warning("Could not read camera names", exc_info=True)
    return devices


def angle_label(index, name):
    default = f"Angle {index + 1}"
    return f"{index + 1} · {name}" if name and name != default else default
