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
