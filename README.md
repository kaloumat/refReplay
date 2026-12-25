# Tatami Replay 0.24.0

A Python desktop workstation for judo referee replay. Record one or two camera
angles, review while capture continues, create clips, and export standalone videos.
Everything runs locally.

## Download for Windows

Sign in to GitHub and open [Windows builds](https://github.com/kaloumat/refReplay/actions/workflows/windows-installer.yml).
Select a successful run for the desired commit. Under **Artifacts**, choose
one of two downloads for Windows 10 or 11 x64. Both include Python and are
unsigned. Close any running copy before starting another.

* **Portable** — Extract the entire `TatamiReplay-…-Windows-x64-Portable.zip`
  to a writable folder and run `TatamiReplay.exe`. No installation is required.
  Keep `portable.flag` and the payload folder beside the launcher. Settings,
  logs and default recordings live under `Data` in that folder. To upgrade,
  extract a new copy separately and move your `Data` folder into it.
* **Installer** — Download `TatamiReplay-…-Windows-x64-Installer.zip`.
  Extract the ZIP and run the included `Setup.exe` file.

The window title shows the installed version. From a source checkout, run
`python -m judo_replay --version` to print it without opening a window.

## Install and run

Requires Python 3.10+ and a Windows, macOS, or Linux desktop.

```sh
python -m venv .venv
```

Activate on Windows:

```powershell
.venv\Scripts\Activate.ps1
```

Or on macOS/Linux:

```sh
source .venv/bin/activate
```

From the project folder:

```sh
python -m pip install -e .
python -m judo_replay
```

When upgrading a source checkout, rerun `python -m pip install -e .` to install
camera discovery and video dependencies. PyAV supplies FFmpeg and x264 for H.264
recording. No separate FFmpeg command-line installation is required.

The installed `judo-replay` command also starts the app. Optionally set the
recording location at launch:

```sh
python -m judo_replay --recordings /path/to/recordings
```

If Linux reports missing Qt runtime libraries, install your distribution's
Qt/X11 dependencies (commonly `libegl1`, `libopengl0`, `libxcb-cursor0`, and
`libxkbcommon-x11-0` on Debian/Ubuntu).

## Camera recording and replay

1. Wait for the camera scan, then select **Input 1**. Optionally choose a different
   camera for **Input 2**; leave it disabled for one-camera operation.
2. Choose **Connect cameras**. The app probes camera indices 0–9 in the background;
   **Add index…** adds another index to both input menus. A compatible USB HDMI
   capture device can also appear as a camera. The same input cannot be selected
   twice. Disconnect before changing camera selections.
3. Check both live monitors. **Demo angle 1** and **Demo angle 2** provide synthetic
   views of a shared moving scene when no hardware is available.
4. Choose **Recording location…**, then **Start recording**. Both cameras record
   against a shared monotonic clock. The app requests 1280 × 720 at 30 fps; your
   hardware can negotiate a different mode. Actual resolution and measured frame
   processing rates appear below the monitors.
5. Drag the timeline, jump backward, pause, play, or step frames. Recording
   continues independently of review. Speeds include reverse, slow motion, and 2×.
6. Switch **Angle** (keys **1 / 2**) without changing the replay time or playback
   state. The nearest captured timestamp is selected. The GUI displays the actual
   selected frame timestamp and its offset from session time. Repeated switching
   does not accumulate rounding drift.
7. **LIVE** follows the latest session time. The small camera monitors always
   show the current inputs independently of recorded review.
8. **Stop recording** finalizes both tracks and retains their footage for replay.
   The live monitors continue. **Open saved session…** opens a folder containing
   `session.json`, including recordings from versions 0.1 and 0.2.

The slider and frame buttons act on the selected angle's captured frames.
Different camera rates and frame counts are supported. If an angle has no
frames, the review says so; outside its recorded range, the nearest boundary
frame is shown with a warning. Playback can continue to the longer track's end.

With two recorded angles, choose **Side by side** or press **S** to compare
the same moment. Angle 1 stays on the left and angle 2 on the right. Each
badge shows the difference between its frame timestamp and the shared clock.
Click a picture or press **1** or **2** to select the angle for frame stepping,
clips and zoom. Its badge turns green. Press **S** again to show only that angle.
In fullscreen, **Both** and **Single** switch layouts. Each picture has its own
zoom and pan position.

Closing the app stops recording, saves pending clip ranges, cancels any export,
and waits for background work to finish.

### Camera names

The input menus show the camera's device name, OpenCV index and resolution
when available. Windows uses DirectShow, Linux uses V4L2 and macOS uses
AVFoundation. If a driver provides no name, the camera keeps its numbered
label. The index distinguishes cameras that report the same model name.

Choose **Rename…** beside either selected input before recording. Enter a
name such as **Left side** and select **Save**. The custom name takes
priority. Clear the field and save to restore the automatic name. This also
works with demo sources and manually added camera indices.

Names persist across restarts. When the driver supplies a stable device ID,
the name follows the camera between inputs and through index changes.
Otherwise the name follows the port or input index. Check the live pictures
after moving cables. Renaming a camera affects the live view and future
recordings. Existing sessions retain the names used when recording started.

Live monitors show the selected inputs. Replay, fullscreen controls and
clip selection use the camera names saved with the recording. Angle numbers
stay fixed within each session, including after a camera reconnects.
Older sessions without names still show **Angle 1** and **Angle 2**.

### Camera failover

If one camera drops out during a two-angle recording, the other keeps
recording. Live follow switches to the surviving angle if necessary. Paused
review and playback keep their position. The offline monitor and recording
indicator show which input is missing. **Stop recording** remains available.

The app retries the same camera index every two seconds after the driver
releases it. The returning camera rejoins its original file on the same
session clock. H.264 requires the original resolution. Check the preview
after reconnecting a USB camera because Windows can reassign camera indices.
Stopping during a retry lets previews recover without restarting recording.
**Disconnect cameras** cancels the retries.

Replay and exported clips mark the missing interval as offline. If the last
camera fails, or a disk or encoding error occurs, the app stops recording and
finalizes the session. Previously captured frames remain available for review.

## Recording settings

New installations default to **FLV · H.264 high quality** with automatic
encoder selection and no added replay delay. Upgrading keeps your saved format,
including JPEG. To change it, open **Settings → Recording** before recording.
The selection applies to both angles and is locked while recording. The portable
copy saves preferences in `Data/settings.ini`. Installed copies use your user account.

| Recording format | Stored image | Default replay |
| --- | --- | --- |
| FLV · H.264 high quality (default) | Full resolution, GPU H.264 or CPU x264 at CRF 17 | Latest recorded frame |
| FLV · H.264 RGB lossless | Exact captured BGR pixels, CRF 0 | Latest recorded frame |
| JPEG · Original | Full input resolution, quality 92 | Latest recorded frame |
| WebP · Adjustable resolution | Original or a long-side limit, quality 1–100 (default 35) | Latest recorded frame |

**FLV · H.264 high quality** saves space by reusing detail from earlier
frames while retaining the input resolution. Fine detail and color can
still change because this mode uses lossy compression and normally 4:2:0
chroma sampling. For pixel-exact recordings, choose **FLV · H.264 RGB
lossless**. This preserves the frames delivered by the camera driver. Sensor
noise or rapid motion can make lossless files much larger than JPEG. Measure
a sample at the venue before planning storage.

Both FLV modes record a single standard video file per angle, without audio
or a second image log. A player with FLV and H.264 support such as VLC can
open these files individually. RGB lossless needs High 4:4:4 Predictive
support. The clip export choices remain MP4 and AVI, both lossy even from
a lossless source. Keep the original video if pixel fidelity matters.

### Hardware acceleration

Select **FLV · H.264 high quality** in **Settings → Recording**. The default
**Automatic (GPU first)** tries NVIDIA NVENC, Intel Quick Sync and AMD AMF
in order. You can also select a specific GPU encoder or **CPU · x264**.
The app tests all camera resolutions together before recording starts.
Wait for **RECORDING** before starting the match. If the selected hardware
cannot deliver immediately replayable frames for every angle, the app uses
x264 for the session. Odd frame dimensions also use x264 to avoid cropping.

The recording header and **Hardware Check** show the encoder actually used.
The GPU quality settings and x264 CRF can produce different file sizes and
detail. Run a check on the target PC using typical camera movement. You can
replay files on a different PC without the original GPU. RGB lossless, JPEG,
WebP and clip exports keep their existing software encoders.

### WebP and optional replay delay

For **WebP**, set **WebP resolution** to **Original** to record the same
dimensions as JPEG from each camera. To save space, limit the long side
to 640 (default), 960, 1280 or 1920 pixels. Limits preserve the aspect
ratio and never enlarge a smaller input. At a 1280 × 720 input, a 960 px
limit produces 960 × 540 and Original gives 1280 × 720.

Resolution and quality are independent. Increasing resolution retains more
spatial detail, but a low quality setting can still blur fine features.
Try Original at quality 80 and check the measured frame rate of both cameras.
Larger frames may slow capture. The larger presets use PyAV's fast libwebp
encoder when available, with OpenCV as the fallback.

**Optional replay delay** is available for every format and input. Choose
**Off** (default) or 1–30 seconds. Both angles share the same delay so
switching cameras keeps you at the same moment. Your choice persists when
you change formats. On upgrade, an active manual WebP delay is retained.

Delay affects only automatic follow. The picture holds at the first frame
until the delay fills. **LIVE** (**L**) skips to the latest frame and
**Delay** (**D**) resumes delayed follow. The live monitors stay current and
the entire recorded range is available for seeking and export. Stopping while
following with a delay pauses at the review point. Press Play to watch the tail.

## Live storage estimate

While recording, the replay controls show free disk space, the combined
storage rate per hour and approximate recording time left. The estimate
uses actual bytes written by each active angle over the last 30 seconds.
It updates every second after the first two readings. The calculation
uses the current free space on the recording drive and reserves 200 MiB
for safe shutdown. Other applications, exports and changes in the scene
can affect the remaining time.

During failover only the surviving camera contributes to the rate. The
estimate briefly returns to **Measuring recording rate…** when a camera
rejoins, until the new rate is known.

In **Settings**, set **Warn when time left falls below** to 1–180 minutes
(default 15) or **Off**. A low estimate highlights the display without
interrupting replay. The disk safety stop stays active even with warnings off.

## Hardware Check

Before recording, connect the cameras and choose **Recording location…** on
the drive you plan to use. Open **Hardware Check** next to **Settings** and
select **Run check**. Include typical action in both views while it samples
the previews. If no cameras are connected, **Run demo check** uses one or
two synthetic inputs according to your input selection.

The check tests all four formats on the same frames, with your saved WebP
resolution and quality. Both angles write concurrently to temporary tracks
in the recording folder. The check verifies playback and removes the test
files when it finishes or you cancel. It is unavailable during recording
and export.

- **Total / h** estimates storage for one hour at the measured input rates.
  With two cameras the table also shows each angle separately. **Time left**
  uses the free space on the selected drive, leaving 200 MiB in reserve.
- **Time used** compares encoding and writing time to the duration of the
  sampled footage, using the busier angle. Formats above 80% or with a
  recording or playback error are excluded from the recommendation.
- The check favors formats that fit an hour on the drive, then full input
  resolution, then the smallest estimated size. **Use recommendation**
  saves only the format for future recordings. **Close** leaves settings
  unchanged. You can also choose any format in **Settings**.

These are short estimates. Motion, camera noise, lighting, replay and other
applications affect the results. Demo footage compresses especially well.
Run the check with the actual cameras at the venue and allow extra space.

## Fullscreen replay picture

Choose **Fullscreen [F11]** above the main replay picture, press **F11**, or
**double-click the replay picture**. The picture keeps its aspect ratio with
black bars where needed. A panel below it provides the timeline, playback
controls, speed, live follow, delay (when configured), angle selection and zoom.

Choose **Hide [H]** for the full picture. Press **H** or **right-click the
picture** to show or hide the panel without interrupting replay. Choose
**Exit [Esc]**, press **Esc** or **F11**, or double-click again to return to
the prior normal or maximized window.

Press **Z** in fullscreen to cycle through **2×**, **4×** and **1×**. Drag
the magnified picture with the left mouse button to pan. Zoom follows the same
region during playback and resets when you leave fullscreen. It only changes
the display. Recordings and exports retain the entire picture.

Recording continues during fullscreen. Keyboard controls remain available:
Space to play/pause, Left/Right for individual frames, Shift + Left/Right to jump,
1/2 to switch angles, L for live follow, and I/O/C for clip marks/centered clips.
The small camera monitors remain independent live previews in the normal layout;
fullscreen applies to the main replay picture. No second application window opens.

## Create clips with In and Out

1. Seek to the beginning of the action and choose **Set In** (key **I**).
2. Seek to its end and choose **Set Out** (key **O**).
3. Optionally type a clip name, then choose **Create marked clip**. Press
   **Esc** in the name field to keep the text and resume using replay shortcuts.

Out must be later than In. Marks use the shared session clock, so you can inspect
another angle while setting them. Creation intersects the range with the chosen
angle's currently recorded footage and explicitly notes any boundary trimming.
Saving a clip clears In and Out, including for automatic and centered clips.
If saving fails, the name and marks stay available for another attempt.
The new clip appears in **Clips**. Tatami Replay saves its name and range in
`clips.json` inside the session. Reopen the session to see the clips again.

### Save automatically with Set Out

Check **Auto clip on Out** to save immediately when you press **Set Out**
(default key **O**). Out uses the current replay position, including any delay.

- Press **I** at 01:03 and **O** at 01:20 to save the full 17 seconds.
- Press **O** without setting In to save the preceding **Length**. With a
  10-second length, **O** at 01:20 saves 01:10–01:20. Playing or reviewing
  an existing clip doesn't count as setting In.

You can type a name, press **Esc**, then press **O**. Near the start of a
recording, the clip is shortened to the available footage. If no earlier
footage is available, the name stays in the field for the next attempt.
Fullscreen shows a brief confirmation. The checkbox starts off. Tatami Replay
remembers its setting and the shared **Length** value between launches.

## Create a centered short clip

Set **Length** to the total duration, seek to the action, and choose
**Centered clip** (key **C**). The replay point is the center.

For example, with a 10-second length at session time 01:20, the requested range
is 01:15–01:25: five seconds before and five seconds after that point.

- Near the start of the recording, unavailable earlier footage is trimmed. The
  window is not shifted, so the replay point remains the requested center.
- While recording, a future Out point is kept: the clip shows **Waiting** until
  that footage arrives, then becomes **Ready** automatically. Capture continues.
- If recording ends before that Out point, the request is
  shortened to the last available frame with a trimming note. On reopening an
  interrupted session, the same finalization occurs.
- For a stopped recording, both boundaries are immediately intersected with
  available footage. Clips with no usable range show **Unavailable** and cannot
  be exported.

Waiting clips cannot be exported prematurely. Keyboard shortcuts are disabled
while typing names or editing numeric fields, so typing does not create clips.

## Play saved clips

The scrollable **Clips** list shows each clip's name, camera, In point, length
and status. You can play clips while both cameras continue recording.

- In a two-camera session, hover over a clip or focus its row with the
  keyboard. In the **Camera** column, click **▶ 1** or **▶ 2** to start
  that clip on one camera. Hover over a button to see the camera name.
  The buttons stay disabled until the clip is ready, and a camera with no
  footage in the range stays disabled. The choice applies to playback only.
  The saved camera and clip range stay unchanged.
- Double-click a **Ready** clip, press **Enter** on its row, or select it and
  choose **Play clip**. Replay switches to the original camera, restores the
  marks and stops at Out by default. Reverse playback runs from Out to In.
- **Play all** plays the clips that are ready when you click, in
  creation order. The list highlights the current clip as playback advances.
- Turn on **Loop** before or during replay to repeat one clip or the full
  **Play all** sequence. The button also appears in fullscreen during clip
  playback. Turn it off to finish the current pass. Loop starts off in each
  new or reopened session.
- **Space** pauses or resumes. Seeking, stepping a frame, or choosing **LIVE**
  or **Delay** exits clip playback.
- **Review** pauses at In for frame-by-frame inspection. The normal **Play**
  control can then continue past Out on the session timeline.

**Delete** removes the selected clip from the list and keeps the recordings
and exported files. To change a range, set new marks and create a replacement
clip, then delete the old one.

## Export clips

1. Select a saved clip in **Clips**.
2. Choose the camera to export or select **Both angles**. The initial
   choice follows the angle used to create that clip. Both produces separate
   videos of the same requested session range, not a combined or edited video.
3. Choose **MP4** (MPEG-4 Part 2 / `mp4v`) or **AVI / MJPEG**, and an output frame
   rate (default 30 fps; allowed range 1–120).
4. Choose **Export clip…**, then select a destination folder.

Export runs in a background thread with progress and cancellation. You can keep
recording, seeking, playing, and switching angles. Opening a different session
or starting a new recording is disabled until export finishes. Stopping the
current recording remains available. Cancel removes the unfinished files.

Exports use normal session speed regardless of the review speed setting. Frames
are sampled by acquisition timestamp at a constant output rate. The nearest
source frame is repeated or skipped as needed. Camera outages between
recorded frames appear as an offline notice for the missing duration.
Out is an exclusive sampling boundary. The encoded duration can differ
from the chosen range by less than one output frame. Exports contain no audio.

Each angle is intersected with its available captured range. If an angle lacks
part of the requested interval, its video is shorter; the completion message
notes trimming. If it has no overlap, the export fails without publishing a
partial set. Missing frames inside a range appear as held nearest frames.

Output names include a unique suffix, a filename-safe version of the saved
camera name when available, and the angle number. The camera name appears
in the filename and metadata only, leaving the image clear. Existing files are
never overwritten. A companion JSON file records the full camera name, requested clip range,
effective range for each angle, frame rate, frame count, and whether it was
trimmed. Videos are encoded to temporary files and fully decoded for validation
before publication. If a multi-angle export fails or is cancelled, its staged
outputs are removed. Failure to clean up a file is reported explicitly.

MP4 codec availability depends on the OpenCV build on your machine. If opening
that encoder fails, select AVI / MJPEG. Output dimensions are made even, and
resolution changes within a recording are fitted with padding into the first
frame's canvas. High-resolution export can compete with capture for CPU and
disk bandwidth; test your target setup before an event.

## Keyboard controls

These are the default keys. Before recording, open **Settings → Keyboard
shortcuts**, select a field and press a key or key combination. Clear the
field to disable it. Each combination can control one action. Saving applies
the new keys immediately. **Restore default keys** resets the whole list.
Start / stop recording has no shortcut until you assign one.

| Key | Action |
| --- | --- |
| Space | Pause live review, or play/pause recorded review |
| Left / Right | Previous / next captured frame; pauses review |
| Shift + Left / Right | Back / forward five seconds |
| Home / End | First / last frame of selected angle |
| L | Follow the latest recorded frame |
| D | Restore the configured delay during recording |
| 1 / 2 | Switch recorded angle at the same replay time |
| S | Toggle side-by-side replay with two angles |
| I / O | Set clip In / Out at the current session time |
| C | Create centered clip with the selected total Length |
| F11 / double-click replay picture | Enter or leave fullscreen replay |
| H / right-click picture | Hide or show fullscreen controls |
| Z | Cycle fullscreen zoom (2×, 4×, 1×), drag to pan |
| Esc | Leave the clip name field with the text intact, or exit fullscreen |

## Session storage and recovery

Recordings default to `Data/recordings/` in portable mode and
`~/JudoReplay/recordings/` otherwise. Each session contains
`session.json`, one or two tracks (`camera-1.flv` and optionally `camera-2.flv`
for H.264, or `.jfr` files for JPEG/WebP) and `clips.json` once a clip is
created. Keep the entire folder to reopen the recording and its clips.
Exports are standalone MP4/AVI files.

Version 2 sessions use FLV with a shared millisecond clock. Capture flushes
each H.264 packet immediately, without B-frame reordering. A keyframe at least
every 15 frames bounds the work needed for seeking or stepping backward.
Replay and export have independent decoders. Changing a camera's resolution
during a video recording stops the recording. Start a new session to use
the new resolution. Older versions of Tatami Replay cannot open v2 sessions.

The version 1 track layout uses the eight-byte magic `JUDORPL1`, followed
by little-endian records of float64 timestamp, uint32 payload length and
encoded image bytes. New sessions describe the codec, quality and optional
long-edge limit in the `recording` field of `session.json`. Replay and export
auto-detect JPEG or WebP from each image, including older JPEG sessions
without this field. Frames are written independently
for precise random access while recording, without waiting for a video container
to finalize. An incomplete final record is ignored on reopen and reported;
complete previous frames remain readable. A clean stop flushes and fsyncs tracks.
Power loss, filesystem corruption, and device failure can still lose data.

Clips use an atomic JSON write. Invalid clip metadata is reported on load rather
than silently overwritten. Opening a long session indexes frames in the background.
The frame index grows with recording length. The video encoder and decoder
keep a limited set of reference frames in RAM. Export snapshots the index
and uses independent file handles, avoiding a shared seek cursor with live
replay.

JPEG tracks can be large. Measure a trial recording with your actual cameras
before budgeting space. Capture stops below 200 MiB free (checked every second),
on write failure, or if no cameras remain available. Export disk failures
are reported and do not stop the camera workers by themselves; the capture
workers still enforce their own disk checks.

## Timing limits and troubleshooting

Two-camera alignment uses software acquisition timestamps recorded when camera
reads return. USB buffering, device latency, and exposure timing are not
calibrated or compensated. This is not hardware synchronization or genlock.
Check the timing of the actual camera pair and confirm that CPU, USB bandwidth,
and disk performance are adequate for simultaneous capture and export.

If a camera is missing, grant camera permissions to your terminal/Python app,
close other camera apps, reconnect it, and scan again. On Linux the user needs
access to `/dev/video*`. Unresponsive camera drivers can delay discovery or
shutdown; the app waits for an active read rather than forcibly killing it.

## Development

```sh
python -m pip install -e ".[test]"
python -m pytest -q
```

Tests cover storage concurrency and recovery, dual-camera replay, clip timing,
future-footage handling, actual MP4/AVI encoding and decoding, both-angle export,
cancellation, encoder errors, and the offscreen desktop workflow. See
`VERIFICATION.md` for the exact result. No physical camera was available here;
Windows/macOS backends and event-length performance need target-machine testing.

| Module | Responsibility |
| --- | --- |
| `capture.py` | Camera discovery, one worker per input, two demos, shared recording origin |
| `cameras.py` | Device names, capture backends and camera identities |
| `storage.py` | Track indices, random access, recovery, sessions, atomic JSON |
| `video.py` | H.264 encoding, FLV packet indexing and keyframe-based replay |
| `playback.py` | Shared session clock, nearest-frame angle switching, frame transport |
| `clips.py` | Marked/centered clip ranges, persistence, future-footage finalization |
| `clip_list.py` | Session clip list, selection and playback status |
| `export.py` | Independent snapshots, timestamp resampling, background export, validation |
| `settings.py` | Recording preferences and Settings dialog |
| `shortcuts.py` | Keyboard bindings and shortcut editor |
| `app.py` | Desktop UI, recording/replay controls, clip selection, export progress |

API references: [Qt for Python](https://doc.qt.io/qtforpython-6/) and
[OpenCV VideoWriter](https://docs.opencv.org/4.13.0/dd/d9e/classcv_1_1VideoWriter.html).

## License

Project source is MIT licensed. Third-party dependencies have their own licenses;
review Qt/PySide6, FFmpeg and x264 distribution obligations when shipping a bundled executable.
