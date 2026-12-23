import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
from zipfile import ZipFile

import pytest


ROOT = Path(__file__).resolve().parents[1]
PACKAGING = ROOT / "packaging/windows"


def test_portable_zip_has_separate_manifest_and_leaves_installer_untouched(tmp_path):
    pytest.importorskip("tomllib")  # The packaging host requires Python 3.11+.
    build = runpy.run_path(str(PACKAGING / "build.py"))
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    files = ("TatamiReplay.exe", "INSTALL-WINDOWS.txt", "payload-test/app.py")
    for name in files:
        path = bundle / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(name.encode())
    manifest = {name: build["sha"](bundle / name) for name in files}
    build["build_portable"](bundle, tmp_path, "test", manifest)
    assert tuple(manifest) == files
    assert not (bundle / "portable.flag").exists()
    assert (bundle / "INSTALL-WINDOWS.txt").is_file()
    archive = tmp_path / "TatamiReplay-test-Windows-x64-Portable.zip"
    assert archive.with_suffix(".zip.sha256").read_text().split() == [build["sha"](archive), archive.name]
    with ZipFile(archive) as z:
        contents = json.loads(z.read("TatamiReplay/FILES.sha256.json"))
        assert set(contents) == {"TatamiReplay.exe", "payload-test/app.py", "portable.flag", "PORTABLE.txt"}
        assert set(z.namelist()) == {"TatamiReplay/" + n for n in [*contents, "FILES.sha256.json"]}
        for name, digest in contents.items():
            assert hashlib.sha256(z.read("TatamiReplay/" + name)).hexdigest() == digest


def test_portable_launcher_keeps_preferences_and_recordings_relative_after_move(tmp_path):
    root = tmp_path / "Portable copy"
    payload = root / "payload-test"
    payload.mkdir(parents=True)
    (root / "portable.flag").touch()
    shutil.copy2(PACKAGING / "launch.pyw", payload)
    # Exercise the actual entry point in a separate Qt process. Skip device
    # discovery, write one preference, and exit on the first event loop turn.
    bootstrap = """
import runpy, sys
from judo_replay import app
app.discover_cameras = lambda: []
app.camera_devices = lambda: {}
class Window(app.MainWindow):
    def show(self):
        print('Recording folder', self.root)
        print('Previous key', self.settings.value('shortcuts/split', 'default'))
        self.settings.setValue('shortcuts/split', 'F9')
        self.settings.sync()
        app.QTimer.singleShot(0, app.QApplication.instance().quit)
app.MainWindow = Window
runpy.run_path(sys.argv.pop(1))
"""

    def launch(folder, *options):
        env = dict(os.environ, LOCALAPPDATA=str(tmp_path / "profile"), QT_QPA_PLATFORM="offscreen")
        subprocess.run([sys.executable, "-B", "-c", bootstrap, str(folder / "payload-test/launch.pyw"),
                        *options], cwd=ROOT, env=env, check=True, timeout=30)
        assert (folder / "Data/settings.ini").is_file()
        assert not (tmp_path / "profile/TatamiReplay").exists()
        return (folder / "Data/logs/startup.log").read_text(encoding="utf-8")

    first = launch(root)
    assert str(root / "Data/recordings") in first and "Previous key default" in first
    moved = root.rename(tmp_path / "Moved")
    second = launch(moved)
    assert str(moved / "Data/recordings") in second and "Previous key F9" in second
    assert str(tmp_path / "External") in launch(moved, "--recordings", str(tmp_path / "External"))
