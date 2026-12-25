import json
import threading
import cv2
import numpy as np
import pytest
from judo_replay.storage import FrameStore, HEADER, create_session_tracks, has_footage, open_session_tracks
from judo_replay.playback import Transport
from judo_replay.clips import range_clip
from judo_replay.capture import CaptureWorker, CaptureSettings


def populated(tmp_path):
    path,stores = create_session_tracks(tmp_path,["one","two"])
    for t in [.01,.05,.09,.13,.17,.21,.25,.29]:
        stores[0].append(b"first",t)
    for t in [.025,.085,.145,.205]:
        stores[1].append(b"second",t)
    return path,stores


def test_footage_in_range_excludes_empty_tracks_and_camera_outages(tmp_path):
    _, tracks = create_session_tracks(tmp_path, ["one", "two"])
    try:
        first, second = tracks
        assert not has_footage(tracks, 0., 1.)
        for t in (1., 2.):
            first.append(b"frame", t)
        first.mark_disconnect(0)
        for t in (5., 6.):
            first.append(b"frame", t)
        assert not has_footage([first], 0., 1.)
        assert has_footage([first], 0., 1.5)
        assert not has_footage([first], 2., 5.)
        assert has_footage([first], 3., 5.5)
        for t in (3., 4.):
            second.append(b"frame", t)
        assert not has_footage(tracks, 0., 6.)
        second.mark_disconnect(1)
        for t in (5.5, 6.):
            second.append(b"frame", t)
        assert not has_footage(tracks, 0., 5.5)
        assert has_footage(tracks, 0., 6.)
    finally:
        for track in tracks:
            track.close()


def test_clip_playback_respects_marks_speed_pause_and_angle_switches(tmp_path):
    _, stores = populated(tmp_path)
    try:
        tr = Transport()
        tr.attach(stores[0], tracks=stores, live=True)
        clip = range_clip("Hold", .04, .18, 1, (0, .2))
        tr.speed = .5
        tr.play_clips([clip], 10)
        assert tr.store is stores[1] and tr.position == clip.start and not tr.live
        tr.pause(10.1)
        assert tr.position == pytest.approx(.09) and not tr.playing
        tr.switch_store(stores[0], 20)
        tr.play(30)
        tr.tick(30.3)
        assert tr.position == clip.end and not tr.playing and tr.clip is None
        assert tr.store is stores[0]
        tr.speed = -1
        tr.play_clips([clip], 40)
        tr.tick(40)
        assert tr.position == clip.end and tr.playing
        tr.tick(41)
        assert tr.position == clip.start and not tr.playing
    finally:
        for store in stores:
            store.close()


def test_clip_queue_skips_unfinished_clips_and_cancels_on_navigation(tmp_path):
    _, stores = populated(tmp_path)
    try:
        tr = Transport()
        tr.attach(stores[0], tracks=stores)
        first = range_clip("First", .05, .13, 0, (0, 1))
        waiting = range_clip("Later", .1, .4, 0, (0, 1))
        second = range_clip("Second", .025, .145, 1, (0, 1))
        tr.play_clips([first, waiting, second], 10, recording=True)
        stores[0].append(b"new", .5)
        tr.tick(11)
        assert tr.clip == second and tr.position == second.start and tr.store is stores[1]
        tr.tick(12)
        assert tr.clip is None and tr.position == second.end and not tr.playing
        for action in (lambda: tr.seek(0), lambda: tr.seek_time(.15),
                       lambda: tr.step(1), lambda: tr.follow_live(.05)):
            tr.play_clips([first, second], 20)
            action()
            tr.tick(21)
            assert tr.clip is None and not tr.playing
        assert tr.live and tr.position == pytest.approx(.45)
        tr.play_clips([first, second], 30)
        tr.remove_clip(second)
        tr.tick(31)
        assert tr.position == first.end and not tr.playing
    finally:
        for store in stores:
            store.close()


@pytest.mark.parametrize("speed", [0.5, -2])
def test_loop_single_clip_preserves_pause_speed_and_review_angle(tmp_path, speed):
    _, stores = populated(tmp_path)
    try:
        tr = Transport()
        tr.attach(stores[0], tracks=stores)
        clip = range_clip("Throw", .05, .17, 0, (0, 1))
        start, stop = (clip.start, clip.end) if speed > 0 else (clip.end, clip.start)
        tr.speed = speed
        tr.loop_clips = True
        tr.play_clips([clip], 0)
        tr.switch_store(stores[1], .01)
        tr.pause(.02)
        tr.tick(2)
        assert not tr.playing and tr.position == pytest.approx(start + .02 * speed)
        tr.play(3)
        for now in (4, 5):
            tr.tick(now)
            assert tr.playing and tr.clip == clip and tr.position == start
            assert tr.store is stores[1] and tr.speed == speed
        tr.loop_clips = False
        tr.tick(6)
        assert tr.position == stop and not tr.playing and tr.clip is None
    finally:
        for store in stores:
            store.close()


def test_loop_play_all_keeps_ready_snapshot_and_handles_deletion(tmp_path):
    _, stores = populated(tmp_path)
    try:
        tr = Transport()
        tr.attach(stores[0], tracks=stores)
        first = range_clip("First", .05, .13, 0, (0, 1))
        second = range_clip("Second", .025, .145, 1, (0, 1))
        later = range_clip("Waiting", .15, .4, 0, (0, 1))
        tr.play_clips([first, second, later], 0, recording=True)
        tr.tick(1)
        assert tr.clip == second
        tr.loop_clips = True
        stores[0].append(b"new", .5)
        tr.tick(2)
        assert tr.clip == first and tr.store is stores[0]
        tr.tick(3)
        tr.remove_clip(first)
        tr.tick(4)
        assert tr.clip == second and tr.store is stores[1] and tr.playing
        tr.remove_clip(second)
        assert not tr.playing and tr.clip is None
        tr.play_clips([first, second], 5)
        tr.tick(6)
        tr.tick(7)
        tr.loop_clips = False
        tr.tick(8)
        assert tr.clip == second
        tr.tick(9)
        assert not tr.playing and tr.clip is None and tr.position == second.end
    finally:
        for store in stores:
            store.close()


def test_concurrent_random_access_and_reopen(tmp_path):
    path,stores = create_session_tracks(tmp_path,["camera"])
    s=stores[0]
    s.append(b"initial",0)
    errors=[]
    def write():
        try:
            for i in range(1,1000):
                s.append(str(i).encode(),i/30)
        except Exception as e:
            errors.append(e)
    worker=threading.Thread(target=write)
    worker.start()
    while worker.is_alive():
        assert s.read(0)==b"initial"
        assert s.read(len(s)-1)
    worker.join()
    s.close()
    loaded=open_session_tracks(path)
    assert len(loaded[0])==1000 and not errors
    assert loaded[0].read(999)==b"999"
    loaded[0].close()


@pytest.mark.parametrize("tail",[b"partial",HEADER.pack(5.,50)+b"half-image"])
def test_partial_track_recovery(tmp_path,tail):
    path,stores=populated(tmp_path)
    for s in stores:s.close()
    with (path/'camera-2.jfr').open('ab') as f:f.write(tail)
    loaded=open_session_tracks(path)
    assert [len(s) for s in loaded]==[8,4]
    assert not loaded[0].recovered_tail and loaded[1].recovered_tail
    for s in loaded:s.close()


def test_timestamp_and_writer_guards(tmp_path):
    s=FrameStore(tmp_path/'test.jfr',True)
    s.append(b"frame",1)
    for t in [-1,.5,float('nan'),float('inf')]:
        with pytest.raises(ValueError):s.append(b"x",t)
    s.finish()
    assert s.read(0)==b"frame"
    with pytest.raises(RuntimeError):s.append(b"x",2)
    s.close()


@pytest.mark.parametrize('filename',['../outside.jfr','camera-1.jfr'])
def test_manifest_guards(tmp_path,filename):
    path,stores=populated(tmp_path)
    for s in stores:s.close()
    p=path/'session.json'
    data=json.loads(p.read_text())
    data['tracks'][1]['file']=filename
    p.write_text(json.dumps(data))
    with pytest.raises(ValueError):open_session_tracks(path)


def test_angle_switching_clock_playback_and_boundaries(tmp_path):
    _,stores=populated(tmp_path)
    try:
        tr=Transport()
        tr.attach(stores[0],tracks=stores)
        tr.seek(3)
        for _ in range(50):
            tr.switch_store(stores[1],10)
            assert tr.position==.13 and tr.index==2
            tr.switch_store(stores[0],10)
            assert tr.position==.13 and tr.index==3
        tr.play(20)
        tr.switch_store(stores[1],20.04)
        assert tr.playing and tr.position==pytest.approx(.17)
        tr.tick(20.08)
        assert tr.playing  # second angle ends sooner than whole session
        tr.tick(21)
        assert tr.position==.29 and not tr.playing
        tr.speed=-1
        tr.play(30)
        tr.tick(31)
        assert tr.position==.01 and not tr.playing
        tr.step(-100)
        assert tr.index==0
        tr.step(100)
        assert tr.index==3
        tr.live=True
        tr.switch_store(stores[0],40)
        assert tr.position==.29
    finally:
        for s in stores:s.close()


def test_frame_step_with_duplicate_timestamps_is_exact(tmp_path):
    s=FrameStore(tmp_path/'test.jfr',True)
    for _ in range(3):s.append(b"frame",0)
    tr=Transport();tr.attach(s)
    tr.seek(0);tr.step(1)
    assert tr.tick(10)==1
    s.close()


def test_demo_capture_stops_and_saves(tmp_path):
    import time
    path,stores=create_session_tracks(tmp_path,['demo','demo2'])
    workers=[CaptureWorker('demo'),CaptureWorker('demo-2',CaptureSettings(fps=17))]
    try:
        for w in workers:w.start()
        for w in workers:assert w.ready.wait(5)
        origin=time.monotonic()+.15
        for w,s in zip(workers,stores):w.start_recording(s,origin)
        deadline=time.monotonic()+5
        while min(len(s) for s in stores)<5 and time.monotonic()<deadline:time.sleep(.01)
        for w in workers:w.stop_recording()
        assert all(len(s)>=5 and 0<=s.timestamp(0)<.2 for s in stores)
        assert workers[0]._origin==workers[1]._origin
        assert cv2.imdecode(np.frombuffer(stores[0].read(0),np.uint8),cv2.IMREAD_COLOR).shape==(720,1280,3)
    finally:
        for w in workers:w.stop_event.set()
        for w in workers:w.join(5)
        for s in stores:s.close()
    assert all(w.error is None for w in workers)


def test_low_disk_stops_capture(tmp_path):
    _,stores=create_session_tracks(tmp_path,['demo'])
    w=CaptureWorker('demo',CaptureSettings(minimum_free_bytes=10**30))
    try:
        w.start();assert w.ready.wait(5)
        w.start_recording(stores[0])
        assert w.finished.wait(5)
        assert 'free' in w.error
    finally:
        w.stop_event.set();w.join(5);stores[0].close()


def test_webp_saves_space_and_preserves_input(monkeypatch):
    from judo_replay.capture import JPEG, WEBP, demo_frame

    image = demo_frame(0)
    encoded = WEBP.encode(image)
    assert len(encoded) < len(JPEG.encode(image))
    assert image.shape == (720, 1280, 3)
    small = image[:160, :120]
    assert cv2.imdecode(np.frombuffer(WEBP.encode(small), np.uint8), cv2.IMREAD_COLOR).shape == small.shape
    monkeypatch.setattr(cv2, "imencode", lambda *args: (False, None))
    with pytest.raises(RuntimeError, match="Settings"):
        WEBP.check_support()


def test_delayed_follow_tracks_shared_clock_and_steps_from_display(tmp_path):
    path, stores = populated(tmp_path)
    try:
        tr = Transport()
        tr.attach(stores[0], live=True, tracks=stores, live_delay=2)
        assert tr.tick(1) == 0 and tr.position == .01
        stores[0].append(b"later", 2.13)
        assert tr.tick(2) == 3 and tr.position == pytest.approx(.13)
        tr.switch_store(stores[1], 3)
        assert tr.position == pytest.approx(.13) and tr.index == 2
        tr.step(-1)
        assert not tr.live and tr.index == 1
        tr.attach(stores[0], live=True)
        assert tr.tick(4) == 8 and tr.position == 2.13
    finally:
        for store in stores:
            store.close()


@pytest.mark.parametrize("limit, expected", [
    (640, (360, 640)), (960, (540, 960)), (1280, (720, 1280)),
    (1920, (1080, 1920)), (None, (1080, 1920)),
])
def test_webp_resolution_limits_preserve_aspect_ratio_and_never_upscale(limit, expected):
    from judo_replay.settings import RecordingPreferences

    profile = RecordingPreferences("webp", webp_max_edge=limit).recording_format
    profile.check_support()
    for shape, output in [((1080, 1920), expected), ((1920, 1080), expected[::-1]),
                          ((119, 213), (119, 213))]:
        encoded = profile.encode(np.full((*shape, 3), 130, np.uint8))
        decoded = cv2.imdecode(np.frombuffer(encoded, np.uint8), cv2.IMREAD_COLOR)
        assert decoded.shape[:2] == output
