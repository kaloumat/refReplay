# Verification — Camera failover and live storage

All 75 tests passed on Linux with Qt offscreen. Simulated cameras disconnected
on each angle, failed repeated attempts to reopen, then rejoined the same JPEG
or H.264 recording. Checks cover gap display and export, stopping during a
retry, loss of the remaining camera and write failures. Storage tests cover
rolling throughput, disk reserve, low-space warnings and resetting the
estimate for a new session. Test physical USB reconnections on the intended
computer because camera index assignment and driver delays vary.

# Verification — Hardware Check

All 66 tests and the runtime diagnostics script passed on Linux with Qt
offscreen. The check ran all four encoders with two connected demo inputs.
Tests also cover a pair of different input rates, saved file sizes, the disk
reserve, unavailable formats, stalled inputs, cancellation, shutdown and
keeping the existing session and settings intact.

As a separate check, a one-second sample of a single 1280 × 720 demo angle
at 30 fps with Gaussian noise (standard deviation 6) gave the following
estimates. The last column extrapolates the longer three-second sample
from the FLV verification below using decimal GB.

| Format | Hardware Check | Three-second sample |
| --- | ---: | ---: |
| JPEG quality 92 | 26.77 GB/h | 26.77 GB/h |
| H.264 CRF 17 | 17.33 GB/h | 16.97 GB/h |
| H.264 RGB lossless | 206.52 GB/h | 206.53 GB/h |

These are synthetic comparisons. Physical cameras, sustained throughput
and native Windows performance have not been verified.

# Verification — replay delay and WebP resolution

All 56 tests passed with Qt offscreen on Linux. Tests cover the optional
delay across all four recording formats and both angles, settings migration,
resolution limits, portrait frames and reopening full-resolution WebP tracks.

Two synthetic inputs recorded at about 30 fps each with WebP Original at
quality 80. For the same 90 demo frames at 1280 × 720, the encoded images
totaled 1.16 MB for WebP at quality 80 and 4.39 MB for JPEG at quality 92,
excluding track headers. The codecs use different quality scales. This is
a comparison at the same resolution, without a claim of equal image quality.
Real camera throughput and disk usage will vary.

# Verification — full-resolution FLV recording

The Linux offscreen suite passed all 46 tests with Python 3.12.14,
PyAV 17.1.0, OpenCV 5.1.0 and NumPy 2.5.5. The runtime diagnostics script
also passed on Linux.

- Both H.264 modes support two demo cameras, instant review, angle switching,
  export during capture and reopening saved sessions. Tests check random
  seeks across keyframes, variable acquisition times and a truncated tail.
- Lossless RGB was compared pixel for pixel with synthetic input, including
  random colors and odd frame dimensions.
- Independent FFprobe decoding counted all 90 frames of each 1280 × 720
  test video. The following sizes are for one angle, 30 fps, three seconds.
  The noisy sample adds independent Gaussian noise (standard deviation 6
  on the 0–255 scale) to each channel of the same demo sequence.

| Test scene | JPEG quality 92 | H.264 CRF 17 | H.264 RGB lossless |
| --- | ---: | ---: | ---: |
| Synthetic demo | 4.40 MB | 0.12 MB | 0.68 MB |
| Demo with added noise | 22.31 MB | 14.14 MB | 172.11 MB |

The results do not predict disk usage at an event. Test both cameras at the
venue. Physical inputs, native Windows execution and sustained recording
have not been verified.

# Verification — version 0.3.0

Validated on 2 November 2026 in a Linux container with Python 3.12,
PySide6 6.12.0, OpenCV 5.0.0, NumPy 2.5.4, and pytest 9.2.0.

`python -m pytest -q`: **27 passed**.

Checks include:

- Concurrent JPEG log appends and random reads; reopen after capture.
- Independent recovery of partial headers and image records in the second angle.
- Timestamp validation, closed-writer behavior, manifest path traversal and
  duplicate track protection.
- Shared replay clock, 50 repeated angle switches without accumulated drift,
  reverse playback, shorter second-angle coverage, exact frame stepping even
  with duplicate timestamps, and shared-origin capture at different frame rates.
- Low-disk recording shutdown.
- Marked clip validation, atomic persistence, deletion, and metadata corruption
  handling; symmetric centered ranges, boundary trimming, waiting for future
  footage, and finalization when recording stops early.
- Real MP4 and AVI encoding followed by complete decoding: frame count,
  dimensions, frame content, timestamp gap handling, and duration verification.
- Both-angle export with overlap trimming, independent stable snapshot reads,
  resolution changes and odd-size padding, cancellation during encoding,
  unavailable encoder handling, and multi-angle failure rollback.
- No overwrite of existing export files.
- Offscreen desktop flow: dual live input, recording, In/Out marks, centered clip
  waiting then becoming ready, both-angle export while recording continues,
  reopening clip metadata, angle switching, and paired shutdown on camera failure.
- Clip-name typing does not trigger replay or clip keyboard shortcuts.

The rendered desktop was inspected. Preview/label geometry and populated
In/Out controls were checked at the minimum window size of 1100 × 860.
The module CLI help entry point was also checked.

No physical camera was available. Camera permissions, Windows/macOS backends,
hardware alignment, sustained event-length capture, and capture/export throughput
must be checked on the target machine. Export codec availability depends on the
OpenCV build there; the tested build encoded and decoded both MP4 and AVI.


## Version 0.3.1 — fullscreen replay

Validated on 21 December 2026 on Linux with Qt's offscreen platform.
`python -m pytest -q`: **33 passed**.

Six added cases cover entering with the button, F11, and double-click; Esc
returning the picture and controls to the normal layout; preservation of aspect
ratio and the prior maximized state; F11 while a text field is focused; continued
recording, play/pause, frame stepping, angle switching and clip shortcuts in
fullscreen; and closing during fullscreen without leaving an orphan window.
The fullscreen and restored window layouts were rendered for visual inspection.

The application update is packaged as a Windows x64 installer with the existing
hash-verified runtime from version 0.3.0. The archive and its extracted file
hashes are checked after compilation. The installer is unsigned, and native
Windows display behavior, installation and camera operation still require
validation on the user's Windows laptop.
