import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys

import pytest

from judo_replay import __version__


ROOT = Path(__file__).resolve().parents[1]


def test_version_command_does_not_open_a_window():
    output = subprocess.check_output(
        [sys.executable, "-m", "judo_replay", "--version"], cwd=ROOT, timeout=30,
        env=dict(os.environ, QT_QPA_PLATFORM="offscreen"), text=True)
    assert output.strip() == f"Tatami Replay {__version__}"


def test_version_bump_checks_every_file_before_writing(tmp_path):
    pytest.importorskip("tomllib")  # The packaging host requires Python 3.11+.
    script = runpy.run_path(str(ROOT / "packaging/version.py"))
    release_version = script["release_version"]
    assert release_version(ROOT) == __version__
    for name in script["REFERENCES"]:
        (tmp_path / name).parent.mkdir(exist_ok=True, parents=True)
        shutil.copyfile(ROOT / name, tmp_path / name)
    with pytest.raises(ValueError):
        release_version(tmp_path, __version__)
    with pytest.raises(ValueError):
        release_version(tmp_path, "65536.0.0")
    next_version = f"{int(__version__.split('.')[0])+1}.0.0"
    license_file = tmp_path / "packaging/windows/THIRD-PARTY.txt"
    original = license_file.read_bytes()
    license_file.write_text("Wrong payload path")
    with pytest.raises(ValueError, match="THIRD-PARTY"):
        release_version(tmp_path, next_version)
    license_file.write_bytes(original)
    assert release_version(tmp_path) == __version__
    release_version(tmp_path, next_version)
    assert release_version(tmp_path) == next_version
    install = (tmp_path / "packaging/windows/INSTALL-WINDOWS.txt").read_text(encoding="utf-8")
    assert f"TatamiReplay-{next_version}-Windows-x64-Setup.exe" in install
