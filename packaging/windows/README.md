# Windows x64 installer and portable builds

## Automatic builds

The [Windows installer workflow](https://github.com/kaloumat/refReplay/actions/workflows/windows-installer.yml)
runs on pushes to `main`, tags beginning with `v` and **Run workflow**.
The build uses the version in `pyproject.toml` and uploads two artifacts.
The installer ZIP contains setup, a SHA-256 checksum, build inputs, instructions
and matching source. The portable ZIP contains the ready-to-run application.
The second job checks both downloads on Windows. It verifies checksums, runs
the portable launcher and diagnostics in a folder with spaces, then installs
the other package silently and tests it independently. Use an artifact
from a successful run. GitHub's artifact retention settings control how long
it remains available.

## Versioning

Run `python packaging/version.py` from the repository root with Python 3.11+
to check the app and packaging files against the version in `pyproject.toml`.
Pass a higher `MAJOR.MINOR.PATCH` number to update all current references.
Increment the minor version for new features and the patch version for fixes
and packaging changes. The workflow checks the numbers before building and
includes the version in both download names.

## Local builds

The installer bundles the Tatami Replay 0.20.1 source, CPython 3.14.10,
PySide6 Essentials/Shiboken6 6.12.0, OpenCV headless 5.0.0.93,
cv2-enumerate-cameras 1.4.0, PyAV 17.1.0
and NumPy 2.5.4. All runtime archive/wheel hashes are pinned in build.py.
Older runtime bundles with different dependencies cannot be reused. Before distributing
a bundle, review the license and corresponding source requirements of its
FFmpeg and x264 binaries as well as Qt. See THIRD-PARTY.txt.
Use F11, the Fullscreen button, or double-click; Esc returns to the controls.

Build host prerequisites: Python 3.11+, pip, pefile, and NSIS 3.11+.
Run from the project directory:

```sh
python -m pip install pefile
python packaging/windows/build.py --makensis /path/to/makensis
python packaging/windows/build.py --format portable --makensis /path/to/makensis
```

On Windows, pass the path to makensis.exe instead. The build downloads the
pinned Windows dependencies when absent. --work chooses a cache directory;
--output chooses the destination for the compiled setup and SHA-256 file.
Each build uses a fresh bundle tree, and creates literal file inclusion and
uninstaller lists. The uninstaller never recursively removes user folders.

`--format installer` is the default. Use `--format portable` for the
standalone ZIP and SHA-256 file, or `--format both` to package the same
runtime twice. NSIS also builds the native portable launcher. The portable
ZIP adds `portable.flag`, `PORTABLE.txt` and its own file manifest. The
launcher uses the adjacent `Data` folder for settings, logs, diagnostics
and default recordings. Extract the whole ZIP to a writable directory.

If the build host cannot access python.org, add `--python-source nuget` to
use the Python Software Foundation's 64-bit CPython package from NuGet.
Both sources use the same Python version with separate pinned checksums.
The installer records the exact URL and hash in `BUILD-INPUTS.json`.
When using `--reuse-bundle`, select the same Python source as the prior build.

The --compiler-temp-shim option is only for a Linux build host without a usable
C-library temporary directory. It points to a host-only shared library that
redirects tmpfile into the selected work directory. It is never distributed in
the Windows runtime and is not required on ordinary build hosts.

The result installs per user, without modifying PATH or an existing Python.
It provides Start menu/desktop shortcuts, startup logging, offline runtime
checks, and Windows Apps uninstall registration. Recordings remain in the
user-selected recording folder (by default ~/JudoReplay/recordings).

The setup is unsigned. Native Windows installation, startup, camera operation
and long recordings must be validated on the target machine. Run the installed
Runtime diagnostics shortcut to check Qt, both H.264 recording modes and
synthetic clip export first.

Use --reuse-bundle /path/to/previous/extracted/installer to reuse runtime files
only after every copied file matches the prior FILES.sha256.json and the runtime
provenance matches the pinned inputs. Application source is always taken from
the current project. Old transient compiler files are never included.

## Application icon

The window, launcher, installer and uninstaller share the multi-resolution
`judo_replay/tatami-replay.ico` file. The shortcuts inherit the launcher's
icon. To regenerate it after editing the SVG, run the following command at
the project root with librsvg and ImageMagick 7 installed.

```sh
rsvg-convert -w 1024 packaging/tatami-replay.svg | magick png:- -depth 8 -define icon:auto-resize=256,128,64,48,32,24,16 judo_replay/tatami-replay.ico
```
