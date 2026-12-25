import os
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
import time
import cv2
import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from judo_replay import app as gui
from judo_replay.clips import ClipBook


def wait_for(predicate,app,timeout=10):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        app.processEvents()
        if predicate():return
        QTest.qWait(10)
    raise AssertionError('Timed out waiting for GUI/background state')


@pytest.fixture
def window(tmp_path,monkeypatch):
    qt=QApplication.instance() or QApplication([])
    qt.setStyle('Fusion');qt.setStyleSheet(gui.STYLE)
    monkeypatch.setattr(gui,'discover_cameras',lambda:[])
    monkeypatch.setattr(gui,'camera_devices',lambda:{})
    settings=gui.QSettings(str(tmp_path/"settings.ini"),gui.QSettings.Format.IniFormat)
    w=gui.MainWindow(tmp_path,settings)
    errors=[]
    monkeypatch.setattr(w,'report',errors.append)
    w.show()
    wait_for(lambda:w.scan_job is None,qt)
    yield qt,w,errors
    w.close()
    wait_for(lambda:not w.workers and w.export_job is None,qt)
    qt.processEvents()


def connect_record(qt,w):
    w.sources2.setCurrentIndex(w.sources2.findData('demo-2'))
    w.connect_camera()
    wait_for(lambda:all(x.ready.is_set() for x in w.workers),qt)
    w.toggle_recording()
    wait_for(lambda:len(w.stores)==2 and all(len(s)>=14 for s in w.stores),qt)


def attach_footage(w, tmp_path, *timestamps, camera_names=None):
    import numpy as np
    from judo_replay.capture import JPEG
    from judo_replay.storage import create_session_tracks

    folder, tracks = create_session_tracks(tmp_path, list(range(len(timestamps))), camera_names=camera_names)
    for angle, (track, times) in enumerate(zip(tracks, timestamps)):
        for i, t in enumerate(times):
            image = np.full((60, 120, 3), 20 + 100 * angle + i, np.uint8)
            track.append(JPEG.encode(image), t)
        track.finish()
    w._attach(folder, tracks, ClipBook(folder))
    w.tick()


def test_auto_clip_on_out_prefers_set_in_then_uses_length(window, tmp_path):
    from PySide6.QtCore import Qt

    qt, w, errors = window
    attach_footage(w, tmp_path, [0., 1., 5., 8.], [.1, 1., 5., 8.])
    assert not w.auto_clip_on_out.isChecked()
    w.select_angle(1)
    w.seek(1)
    w.out_button.click()
    assert w.mark_out == 1 and not w.book.clips
    w.set_in()
    w.auto_clip_on_out.click()
    w.short_duration.setValue(2.5)
    w.seek(3)
    w.activateWindow()
    w.clip_name.setFocus()
    qt.processEvents()
    QTest.keyClicks(w.clip_name, "Ippon")
    QTest.keyClick(w.clip_name, Qt.Key.Key_Escape)
    QTest.keyClick(w.review_view, Qt.Key.Key_O)
    clip, = w.book.clips
    assert (clip.name, clip.angle, clip.start, clip.end) == ("Ippon", 1, 1., 8.)
    assert w.selected_clip() == clip and not w.clip_name.text()
    assert w.mark_in is w.mark_out is None and not w.create_button.isEnabled()
    w.out_button.click()
    assert (w.selected_clip().start, w.selected_clip().end) == (5.5, 8.)
    assert w.mark_in is w.mark_out is None
    w.seek(1)
    w.out_button.click()
    early = w.selected_clip()
    assert (early.start, early.end) == (.1, 1.) and early.requested_start == -1.5
    assert w.mark_in is w.mark_out is None and "Trimmed" in early.note
    w.seek(0)
    w.clip_name.setText("Keep this")
    w.out_button.click()
    assert len(ClipBook.load(w.session_path).clips) == 3 and w.clip_name.text() == "Keep this"
    assert not errors


def test_marked_clip_clears_marks_only_after_save(window, tmp_path, monkeypatch):
    qt, w, errors = window
    attach_footage(w, tmp_path, [0., 1., 2., 4.])
    w.in_button.click()
    w.seek(2)
    w.out_button.click()
    assert (w.mark_in, w.mark_out) == (0., 2.) and not w.book.clips
    w.clip_name.setText("Hold")
    with monkeypatch.context() as patch:
        def fail_save(clip):
            raise OSError("Disk full")
        patch.setattr(w.book, "add", fail_save)
        w.create_button.click()
    assert errors == ["Disk full"] and w.clip_name.text() == "Hold"
    assert (w.mark_in, w.mark_out) == (0., 2.) and w.create_button.isEnabled()
    w.create_button.click()
    assert w.selected_clip().name == "Hold" and w.mark_in is w.mark_out is None
    assert not w.create_button.isEnabled() and w.mark_label.text().count("—") == 2
    w.in_button.click()
    w.seek(3)
    w.out_button.click()
    w.center_button.click()
    assert len(w.book.clips) == 2 and w.mark_in is w.mark_out is None


def test_auto_out_keeps_invalid_in_for_retry_and_ignores_replayed_marks(window, tmp_path):
    qt, w, errors = window
    attach_footage(w, tmp_path, [0., 2., 3., 6., 10.])
    w.auto_clip_on_out.click()
    w.short_duration.setValue(2.)
    w.seek(2)
    w.in_button.click()
    w.clip_name.setText("Throw")
    w.seek(1)
    w.out_button.click()
    assert not w.book.clips and w.mark_in == 3. and w.clip_name.text() == "Throw"
    w.seek(3)
    w.out_button.click()
    clip, = w.book.clips
    assert (clip.start, clip.end) == (3., 6.) and w.mark_in is w.mark_out is None
    w.play_clip_button.click()
    assert (w.mark_in, w.mark_out) == (3., 6.)
    w.seek(4)
    w.out_button.click()
    assert (w.selected_clip().start, w.selected_clip().end) == (8., 10.)
    assert w.mark_in is w.mark_out is None and not errors


def test_auto_out_in_fullscreen_keeps_recording_and_remembers_length(window, tmp_path):
    from PySide6.QtCore import Qt

    qt, w, errors = window
    connect_record(qt, w)
    w.auto_clip_on_out.click()
    w.short_duration.setValue(1.5)
    w.toggle_picture_fullscreen()
    qt.processEvents()
    w.seek(8)
    stamp = w.store.timestamp(8)
    QTest.keyClick(w.review_view, Qt.Key.Key_O)
    clip, = w.book.clips
    assert clip.requested_start == pytest.approx(stamp - 1.5) and clip.end == stamp
    assert w.recording and clip.name in w.picture_hint.text()
    w.exit_picture_fullscreen()
    w.stop_recording()
    w.settings.sync()
    reopened = gui.MainWindow(tmp_path, gui.QSettings(w.settings.fileName(), gui.QSettings.Format.IniFormat))
    try:
        assert reopened.auto_clip_on_out.isChecked() and reopened.short_duration.value() == 1.5
    finally:
        reopened.close()
    assert not errors


def test_gui_marks_centered_clip_export_while_recording_and_reopen(window,tmp_path,monkeypatch):
    qt,w,errors=window
    connect_record(qt,w)
    w.seek(2);w.set_in()
    w.seek(10);w.set_out()
    w.clip_name.setText('Throw')
    w.create_marked()
    assert len(w.book.clips)==1 and w.book.clips[0].name=='Throw'
    assert w.mark_in is w.mark_out is None
    assert w.selected_clip().end > w.selected_clip().start
    position=w.transport.position
    w.select_angle(1)
    assert w.transport.position==position and not w.transport.live
    w.step(1);w.tick()
    w.go_live();w.tick()
    w.short_duration.setValue(.4)
    w.create_centered()
    assert w.selected_clip().status(w.stores,True)=='Waiting'
    wait_for(lambda:w.selected_clip().status(w.stores,True)=='Ready',qt)
    directory=w.session_path
    w.clip_list.selectRow(0)
    w.export_angles.setCurrentIndex(w.export_angles.count()-1)
    w.export_format.setCurrentIndex(1)
    output=tmp_path/'exported'
    output.mkdir()
    monkeypatch.setattr(gui.QFileDialog,'getExistingDirectory',lambda *a:str(output))
    counts=[len(s) for s in w.stores]
    w.export_selected()
    wait_for(lambda:w.export_job is None,qt)
    assert len(list(output.glob('*.avi')))==2
    assert w.recording
    wait_for(lambda:all(len(s)>n+2 for s,n in zip(w.stores,counts)),qt)
    w.stop_recording()
    assert len(ClipBook.load(directory).clips)==2
    monkeypatch.setattr(gui.QFileDialog,'getExistingDirectory',lambda *a:str(directory))
    w.open_saved()
    wait_for(lambda:w.load_job is None,qt)
    assert len(w.stores)==2 and len(w.book.clips)==2
    w.clip_list.selectRow(0);w.review_clip();w.tick()
    assert w.transport.position==w.book.clips[0].start
    assert w.review_view._original is not None
    shot=os.environ.get('JUDO_TEST_SCREENSHOT')
    if shot:
        qt.processEvents()
        w.grab().save(shot)
    assert not errors


def test_created_clip_list_plays_by_button_double_click_and_enter(window, tmp_path, monkeypatch):
    import numpy as np
    from types import SimpleNamespace
    from PySide6.QtCore import Qt
    from judo_replay.capture import JPEG
    from judo_replay.clips import range_clip
    from judo_replay.storage import create_session_tracks

    qt, w, errors = window
    assert w.clip_list.empty.isVisible() and not w.play_clip_button.isEnabled()
    assert not w.play_all_button.isEnabled()
    folder, stores = create_session_tracks(tmp_path, ["A", "B"], camera_names=["Left", "Right"])
    for store in stores:
        for i in range(21):
            store.append(JPEG.encode(np.full((80, 120, 3), 10*i, np.uint8)), i/10)
        store.finish()
    book = ClipBook(folder)
    for name, start, end, angle in [("Throw", .2, .5, 1), ("Missing", 4., 5., 0),
                                    ("Throw", .6, .9, 0), ("Grip", 1., 1.4, 1)]:
        book.add(range_clip(name, start, end, angle, (0, 5)))
    w._attach(folder, stores, ClipBook.load(folder))
    now = 100.
    monkeypatch.setattr(gui, "time", SimpleNamespace(monotonic=lambda: now))
    w.tick()
    qt.processEvents()
    table = w.clip_list
    assert table.rowCount() == 4 and not table.empty.isVisible()
    assert table.item(0, table.NAME).text() == "Throw"
    assert "Right" in table.item(0, table.CAMERA).text()
    assert table.item(1, table.STATUS).text() == "Unavailable"
    table.selectRow(1)
    assert not w.play_clip_button.isEnabled() and not w.export_button.isEnabled()
    table.selectRow(0)
    w.play_clip_button.click()
    assert w.transport.playing and w.transport.position == .2
    assert w.store is stores[1] and w.angles.currentIndex() == 1
    assert (w.mark_in, w.mark_out) == (.2, .5)
    assert "Playing" in table.item(0, table.STATUS).text()
    now += 1
    w.tick()
    assert not w.transport.playing and w.transport.position == .5
    pos = table.visualItemRect(table.item(2, table.NAME)).center()
    QTest.mouseClick(table.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    QTest.mouseDClick(table.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    QTest.mouseRelease(table.viewport(), Qt.MouseButton.LeftButton, pos=pos)
    assert w.transport.clip == book.clips[2] and w.transport.position == .6
    table.selectRow(3)
    QTest.keyClick(table, Qt.Key.Key_Return)
    assert w.transport.clip == book.clips[3] and w.transport.position == 1.
    w.split_button.click()
    assert w.split_button.isChecked()
    w.play_all_button.click()
    assert w.selected_clip() == book.clips[0]
    w.toggle_picture_fullscreen()
    qt.processEvents()
    now += 1
    w.tick()
    assert w.selected_clip() == book.clips[2] and w.angles.currentIndex() == 0
    assert w.store is stores[0] and w.transport.position == .6
    assert all(v.isVisible() for v in w.review_views)
    w.exit_picture_fullscreen()
    w.delete_button.click()
    assert not w.transport.playing and w.transport.clip is None
    assert table.rowCount() == 3 and w.selected_clip() == book.clips[3]
    w.review_clip()
    assert w.transport.position == 1. and not w.transport.playing and not errors


def test_clip_camera_buttons_play_hovered_row_without_changing_saved_angle(window, tmp_path, monkeypatch):
    from types import SimpleNamespace
    from PySide6.QtCore import Qt
    from judo_replay.clips import range_clip

    qt, w, errors = window
    w.resize(1100, 860)
    attach_footage(w, tmp_path, range(7), range(7), camera_names=["Left side", "Right side"])
    w.book.add(range_clip("First", 0., 1., 0, (0., 6.)))
    clip = range_clip("Counter", 2., 4., 1, (0., 6.))
    w.book.add(clip)
    w._attach(w.session_path, *gui.load_bundle(w.session_path))
    w.split_button.click()
    table = w.clip_list
    now = 100.
    monkeypatch.setattr(gui, "time", SimpleNamespace(monotonic=lambda: now))
    qt.processEvents()
    QTest.mouseMove(w.play_clip_button)
    QTest.mouseMove(table.viewport(), table.visualItemRect(table.item(1, table.NAME)).center())
    qt.processEvents()
    assert table.currentRow() == 0 and table.picker.isVisible()
    assert table.picker.geometry() == table.visualItemRect(table.item(1, table.CAMERA))
    assert table.horizontalScrollBar().maximum() == 0
    left, right = table.angle_buttons
    assert "Left side" in left.toolTip() and "Right side" in right.toolTip()
    QTest.mouseMove(left)
    QTest.mouseClick(left, Qt.MouseButton.LeftButton)
    assert w.transport.clip == w.selected_clip() == clip and w.transport.position == 2.
    assert w.angles.currentIndex() == 0 and not w.split_button.isChecked()
    assert w.review_views[0].isVisible() and not w.review_views[1].isVisible()
    assert w.export_angles.currentData() == [1] and ClipBook.load(w.session_path).clips[1] == clip
    w.loop_button.click()
    now += 3
    w.tick()
    assert w.transport.position == 2. and w.store is w.stores[0] and w.transport.playing
    w.loop_button.click()
    w.speed.setCurrentIndex(w.speed.findData(-1.))
    QTest.mouseClick(right, Qt.MouseButton.LeftButton)
    assert w.store is w.stores[1] and w.transport.position == 4.
    now += 3
    w.tick()
    assert not w.transport.playing and w.transport.position == 2.
    QTest.mouseMove(w.play_clip_button)
    assert not table.picker.isVisible() and "Right side" in table.item(1, table.CAMERA).text()
    assert not errors


def test_clip_camera_buttons_follow_scroll_focus_and_camera_gaps(window, tmp_path):
    from PySide6.QtCore import Qt
    from judo_replay.clips import range_clip

    qt, w, errors = window
    attach_footage(w, tmp_path, range(8), [1., 2., 5., 6.])
    w.stores[1].gaps = frozenset({2})
    for i in range(6):
        w.book.add(range_clip(f"Throw {i}", i, i+1, 0, (0., 7.)))
    w.refresh_clips()
    table = w.clip_list
    w.activateWindow()
    qt.processEvents()
    QTest.mouseMove(w.play_clip_button)
    table.setFocus()
    QTest.keyClick(table, Qt.Key.Key_Down)
    assert table.picker.isVisible() and all(b.isEnabled() for b in table.angle_buttons)
    QTest.keyClick(table, Qt.Key.Key_Down)
    left, right = table.angle_buttons
    assert left.isEnabled() and not right.isEnabled() and "Unavailable" in right.toolTip()
    right.click()
    assert not w.transport.playing
    w.review_view.setFocus()
    QTest.mouseMove(table.viewport(), table.visualItemRect(table.item(2, table.NAME)).center())
    table.verticalScrollBar().setValue(table.verticalScrollBar().maximum())
    qt.processEvents()
    assert table.picker.geometry() == table.visualItemRect(table.item(5, table.CAMERA))
    assert right.isVisible() and right.isEnabled()
    QTest.mouseClick(right, Qt.MouseButton.LeftButton)
    assert w.transport.clip == w.book.clips[5] and w.angles.currentIndex() == 1
    w.delete_button.click()
    assert w.transport.clip is None and not w.transport.playing
    attach_footage(w, tmp_path, range(3))
    w.book.add(range_clip("Solo", 0., 2., 0, (0., 2.)))
    w.refresh_clips()
    table.setFocus()
    assert not table.picker.isVisible() and w.play_clip_button.isEnabled() and not errors


def test_clip_loop_button_in_normal_and_fullscreen_playback(window, monkeypatch):
    from types import SimpleNamespace

    qt, w, errors = window
    loop = w.loop_button
    assert not loop.isChecked() and not loop.isEnabled()
    connect_record(qt, w)
    w.seek(2)
    w.set_in()
    w.seek(10)
    w.set_out()
    w.create_marked()
    clip = w.selected_clip()
    now = time.monotonic()
    monkeypatch.setattr(gui, "time", SimpleNamespace(monotonic=lambda: now))
    loop.click()
    assert loop.isChecked() and not w.transport.playing
    w.play_clip_button.click()
    now += 1
    w.tick()
    assert w.transport.playing and w.transport.position == clip.start and w.recording
    w.toggle_picture_fullscreen()
    qt.processEvents()
    assert loop.isVisible() and loop.isChecked() and w.replay_controls.isAncestorOf(loop)
    loop.click()
    now += 1
    w.tick()
    assert not w.transport.playing and w.transport.position == clip.end
    w.exit_picture_fullscreen()
    qt.processEvents()
    assert loop.isVisible() and not loop.isChecked()
    w.play_all_button.click()
    loop.click()
    now += 1
    w.tick()
    assert w.transport.clip == clip and w.transport.playing
    w.live_button.click()
    w.tick()
    assert w.transport.live and w.transport.clip is None and w.recording
    w.stop_recording()
    w._attach(w.session_path, *gui.load_bundle(w.session_path))
    assert not loop.isChecked() and not w.transport.loop_clips and not errors


def test_clip_list_becomes_playable_while_both_cameras_keep_recording(window):
    qt, w, errors = window
    connect_record(qt, w)
    w.short_duration.setValue(.8)
    w.create_centered()
    status = w.clip_list.item(0, w.clip_list.STATUS)
    assert status.text() == "Waiting" and not w.play_clip_button.isEnabled()
    w.clip_list.setFocus()
    assert w.clip_list.picker.isVisible() and not any(b.isEnabled() for b in w.clip_list.angle_buttons)
    wait_for(lambda: status.text() == "Ready", qt)
    clip = w.selected_clip()
    before = [len(store) for store in w.stores]
    assert all(b.isEnabled() for b in w.clip_list.angle_buttons)
    w.clip_list.angle_buttons[1].click()
    assert w.angles.currentIndex() == 1 and w.transport.clip == clip
    wait_for(lambda: not w.transport.playing, qt)
    assert w.transport.position == clip.end and not w.transport.live
    assert w.recording and all(len(store) > n for store, n in zip(w.stores, before))
    w.play_all_button.click()
    w.go_live()
    w.tick()
    assert w.transport.live and w.transport.clip is None and status.text() == "Ready"
    w.delete_button.click()
    assert w.clip_list.rowCount() == 0 and not w.play_clip_button.isEnabled()
    assert not errors


def test_pending_trim_when_remaining_camera_fails(window):
    qt,w,errors=window
    connect_record(qt,w)
    w.go_live();w.tick();w.short_duration.setValue(10)
    w.create_centered()
    desired=w.selected_clip().end
    w.workers[1].error='Simulated camera disconnect'
    w.workers[1].stop_event.set()
    wait_for(lambda:w._reconnect is not None,qt)
    assert w.recording and w.record_button.isEnabled() and not errors
    w.workers[0].error='Remaining camera disconnected'
    w.workers[0].stop_event.set()
    wait_for(lambda:not w.workers,qt)
    assert not w.recording and len(errors)==1 and 'Angle 1' in errors[0]
    assert w.selected_clip().end<desired
    assert w.selected_clip().status(w.stores,False)=='Ready'
    assert all(s._writer is None for s in w.stores)


@pytest.mark.parametrize("codec, angle", [("jpeg", 0), ("h264", 1)])
def test_camera_failover_and_repeated_reconnect_on_same_clock(window, monkeypatch, codec, angle):
    import numpy as np
    from threading import Event
    from judo_replay import capture
    from judo_replay.storage import open_session_tracks

    qt, w, errors = window
    available = Event()
    available.set()
    attempts = []

    class Camera:
        def __init__(self, index):
            attempts.append(index)

        def isOpened(self):
            return available.is_set()

        def set(self, *args):
            pass

        def read(self):
            time.sleep(.025)
            return available.is_set(), np.full((120, 160, 3), 135, np.uint8)

        def release(self):
            pass

    monkeypatch.setattr(capture, "open_camera", Camera)
    monkeypatch.setattr(gui, "RETRY_SECONDS", .08)
    w.apply_preferences(gui.RecordingPreferences(codec))
    w.populate_sources([(7, "Test camera")])
    w.sources.setCurrentIndex(w.sources.findData("demo" if angle else 7))
    w.sources2.setCurrentIndex(w.sources2.findData(7 if angle else "demo-2"))
    w.connect_camera()
    wait_for(lambda: w.record_button.isEnabled(), qt)
    w.record_button.click()
    wait_for(lambda: w.recording and min(map(len, w.stores)) >= 5, qt)
    w.select_angle(angle)
    if angle:
        w.seek(1)
    position = w.transport.position
    survivor = w.workers[1-angle]
    original = w.session_path
    available.clear()
    wait_for(lambda: w._reconnect is not None, qt)
    counts = list(map(len, w.stores))
    wait_for(lambda: len(attempts) >= 3 and len(w.stores[1-angle]) > counts[1-angle]+2, qt)
    assert w.recording and w.record_button.isEnabled() and not errors
    assert w.workers[1-angle] is survivor and len(w.stores[angle]) == counts[angle]
    assert w.angles.currentIndex() == 1
    if angle:
        assert not w.transport.live and w.transport.position == position
    assert w.live_views[angle]._original is None
    available.set()
    wait_for(lambda: len(w.stores[angle]) > counts[angle]+2, qt)
    assert w.session_path == original and w._reconnect is None
    assert w.workers[angle]._origin == survivor._origin and set(attempts) == {7}
    w.record_button.click()
    gap = counts[angle]
    track = w.stores[angle]
    stamp = (track.timestamp(gap-1) + track.timestamp(gap)) / 2
    w.select_angle(angle)
    w.transport.seek_time(stamp)
    w.tick_review()
    assert "offline" in w.review_view.text()
    w.seek(gap)
    w.tick_review()
    assert w.review_view._original is not None
    reopened = open_session_tracks(original)
    try:
        saved = reopened[angle]
        assert saved.in_gap(saved.nearest_index(stamp), stamp)
        assert not saved.in_gap(gap, saved.timestamp(gap))
        assert saved.read_frame(gap).shape == (120, 160, 3)
    finally:
        for store in reopened:
            store.close()
    assert not errors


def test_stop_during_reconnect_does_not_resume_recording(window, monkeypatch):
    qt, w, errors = window
    monkeypatch.setattr(gui, "RETRY_SECONDS", .25)
    connect_record(qt, w)
    w.workers[0].stop_event.set()
    wait_for(lambda: w._reconnect is not None, qt)
    w.record_button.click()
    counts = list(map(len, w.stores))
    wait_for(lambda: w._reconnect is None and w.record_button.isEnabled(), qt)
    assert not w.recording and not errors
    assert list(map(len, w.stores)) == counts and all(s._writer is None for s in w.stores)


def test_write_failure_stops_both_inputs_without_retry(window, monkeypatch):
    qt, w, errors = window
    connect_record(qt, w)
    def fail(*args):
        raise OSError("Drive full")
    monkeypatch.setattr(w.stores[1], "append", fail)
    wait_for(lambda: not w.workers, qt)
    assert not w.recording and w._reconnect is None and "Drive full" in errors[0]
    assert all(s._writer is None for s in w.stores)


def test_duplicate_inputs_rejected_and_invalid_marks(window):
    _,w,errors=window
    w.sources2.setCurrentIndex(w.sources2.findData('demo'))
    w.connect_camera()
    assert not w.workers and 'different cameras' in errors[0]


def test_typing_clip_name_does_not_trigger_replay_shortcuts(window):
    from PySide6.QtCore import Qt

    qt,w,errors=window
    w.activateWindow()
    w.clip_name.setFocus()
    qt.processEvents()
    QTest.keyClicks(w.clip_name,'CLIP I O 1 2')
    assert w.clip_name.text()=='CLIP I O 1 2'
    assert w.mark_in is None and w.mark_out is None
    QTest.keyClick(w.clip_name, Qt.Key.Key_Escape)
    assert w.review_view.hasFocus() and w.clip_name.text() == 'CLIP I O 1 2'
    assert w._shortcuts["markOut"].isEnabled()
    QTest.keyClick(w.review_view, Qt.Key.Key_F11)
    assert w.isFullScreen()
    QTest.keyClick(w.review_view, Qt.Key.Key_Escape)
    assert not w.isFullScreen() and w.clip_name.text() == 'CLIP I O 1 2'
    assert not errors


@pytest.mark.parametrize('entry',['button','keyboard','double_click'])
def test_fullscreen_picture_and_escape_restore_controls(window,entry):
    import numpy as np
    from PySide6.QtCore import Qt
    qt,w,errors=window
    view=w.review_view
    normal=w.centralWidget()
    minimum=w.minimumSize()
    view.set_frame(np.zeros((180,320,3),np.uint8))
    w.activateWindow();view.setFocus();qt.processEvents()
    if entry=='button':QTest.mouseClick(w.fullscreen_button,Qt.MouseButton.LeftButton)
    elif entry=='keyboard':QTest.keyClick(view,Qt.Key.Key_F11)
    else:QTest.mouseDClick(view,Qt.MouseButton.LeftButton)
    wait_for(lambda:w.isFullScreen() and w._fullscreen_page is not None,qt)
    qt.processEvents()
    assert w.centralWidget() is w._fullscreen_page
    assert w.review_view is view and view.isVisible()
    assert not w.record_button.isVisible() and not w.statusBar().isVisible()
    assert view._original.width()==320 and view._original.height()==180
    assert view.pixmap().width()/view.pixmap().height()==pytest.approx(16/9,abs=.01)
    assert view.pixmap().width()<=view.width() and view.pixmap().height()<=view.height()
    QTest.keyClick(view,Qt.Key.Key_Escape)
    wait_for(lambda:not w.isFullScreen() and w._fullscreen_page is None,qt)
    assert w.centralWidget() is normal and w.review_layout.indexOf(view)==1
    assert w.minimumSize()==minimum
    assert w.record_button.isVisible() and w.statusBar().isVisible()
    assert not errors


def test_fullscreen_restores_maximized_window_and_works_while_typing(window):
    from PySide6.QtCore import Qt
    qt,w,errors=window
    w.showMaximized();w.activateWindow();w.clip_name.setFocus();qt.processEvents()
    assert w.isMaximized()
    QTest.keyClick(w.clip_name,Qt.Key.Key_F11)
    wait_for(lambda:w.isFullScreen(),qt)
    QTest.keyClick(w.review_view,Qt.Key.Key_F11)
    wait_for(lambda:not w.isFullScreen() and w.isMaximized(),qt)
    QTest.keyClick(w.review_view,Qt.Key.Key_Escape)
    assert w.isVisible() and w.isMaximized()
    assert not errors


def test_recording_and_replay_keyboard_controls_continue_in_fullscreen(window):
    from PySide6.QtCore import Qt
    qt,w,errors=window
    connect_record(qt,w)
    w.seek(5);w.tick_review();w.toggle_picture_fullscreen()
    wait_for(lambda:w.isFullScreen(),qt)
    QTest.keyClick(w.review_view,Qt.Key.Key_Right)
    assert w.transport.index==6
    QTest.keyClick(w.review_view,Qt.Key.Key_Left)
    assert w.transport.index==5
    QTest.keyClick(w.review_view,Qt.Key.Key_Space)
    assert w.transport.playing
    wait_for(lambda:w.transport.index>5,qt)
    QTest.keyClick(w.review_view,Qt.Key.Key_Space)
    assert not w.transport.playing
    position=w.transport.position
    QTest.keyClick(w.review_view,Qt.Key.Key_2)
    assert w.store is w.stores[1] and w.transport.position==position
    counts=[len(s) for s in w.stores]
    wait_for(lambda:all(len(s)>count+3 for s,count in zip(w.stores,counts)),qt)
    assert w.isFullScreen() and w.recording and w.transport.position==position
    QTest.keyClick(w.review_view,Qt.Key.Key_I)
    assert w.mark_in==position
    QTest.keyClick(w.review_view,Qt.Key.Key_C)
    assert len(w.book.clips)==1 and w.recording
    QTest.mouseDClick(w.review_view,Qt.MouseButton.LeftButton)
    wait_for(lambda:not w.isFullScreen(),qt)
    assert w.recording and w.review_view.isVisible() and not errors


def test_closing_fullscreen_stops_recording_and_leaves_no_orphan_window(window):
    qt,w,errors=window
    connect_record(qt,w)
    w.toggle_picture_fullscreen();qt.processEvents()
    w.close()
    wait_for(lambda:not w.workers and not w.isVisible(),qt)
    assert not w.recording and w._fullscreen_page is None
    assert not errors


def test_default_recording_is_high_quality_flv_on_both_inputs(window):
    import json
    from dataclasses import replace
    from judo_replay.video import H264

    qt, w, errors = window
    assert w.preferences == gui.RecordingPreferences()
    assert w.preferences.recording_format == replace(H264, encoder="auto")
    assert "FLV" in w.format_label.text()
    dialog = gui.SettingsDialog(w, w.preferences)
    assert dialog.codec.currentData() == "h264" and "high quality" in dialog.codec.currentText()
    dialog.close()
    connect_record(qt, w)
    recording = json.loads((w.session_path / "session.json").read_text())["recording"]
    assert recording["codec"] == "h264" and recording["crf"] == 17
    assert all(s.path.suffix == ".flv" and len(s) for s in w.stores)
    assert w.transport.live and w.transport.live_delay == 0 and not errors


def test_invalid_codec_uses_default_and_saved_jpeg_is_preserved(window):
    from judo_replay.capture import JPEG

    _, w, _ = window
    w.settings.setValue("recording/codec", "unknown")
    assert gui.RecordingPreferences.load(w.settings).codec == "h264"
    w.settings.setValue("recording/codec", "jpeg")
    w.settings.setValue("recording/replayDelay", 3)
    saved = gui.RecordingPreferences.load(w.settings)
    assert saved.recording_format == JPEG and saved.delay == 3


def test_settings_and_compact_recording(window, tmp_path, monkeypatch):
    import json
    from PySide6.QtCore import Qt, QTimer
    from judo_replay.settings import RecordingPreferences

    qt, w, errors = window
    assert w.preferences.codec == "h264" and w.preferences.delay == 0

    def choose_webp():
        dialog = qt.activeModalWidget()
        dialog.codec.setCurrentIndex(dialog.codec.findData("webp"))
        dialog.quality.setValue(30)
        dialog.delay.setValue(2)
        dialog.accept()

    QTimer.singleShot(0, choose_webp)
    w.settings_button.click()
    saved = gui.QSettings(w.settings.fileName(), gui.QSettings.Format.IniFormat)
    assert RecordingPreferences.load(saved) == w.preferences == RecordingPreferences("webp", 30, 2)

    def cancel():
        dialog = qt.activeModalWidget()
        dialog.delay.setValue(0)
        dialog.reject()

    QTimer.singleShot(0, cancel)
    w.settings_button.click()
    assert w.preferences.delay == 2

    connect_record(qt, w)
    assert not w.settings_button.isEnabled() and w.delay_button.isVisible()
    directory = w.session_path
    manifest = json.loads((directory / 'session.json').read_text())
    assert manifest["recording"] == {"codec": "webp", "quality": 30, "max_edge": 640}
    assert all(s.read(0)[8:12] == b"WEBP" for s in w.stores)
    assert w.transport.live_delay == 2
    w.activateWindow()
    w.review_view.setFocus()
    qt.processEvents()
    QTest.keyClick(w.review_view, Qt.Key.Key_L)
    assert w.transport.live and w.transport.live_delay == 0
    QTest.keyClick(w.review_view, Qt.Key.Key_D)
    assert w.transport.live and w.transport.live_delay == 2
    w.stop_recording()
    assert w.settings_button.isEnabled() and not w.transport.live
    assert w.transport.live_delay == 0

    # Loading a compact session and exporting it require no preference changes.
    monkeypatch.setattr(gui.QFileDialog, "getExistingDirectory", lambda *args: str(directory))
    w.open_saved()
    wait_for(lambda: w.load_job is None, qt)
    assert w.review_view._original.size().toTuple() == (640, 360)
    w.seek(1)
    w.set_in()
    w.seek(10)
    w.set_out()
    w.create_marked()
    w.export_angles.setCurrentIndex(2)
    w.export_selected()
    wait_for(lambda: w.export_job is None, qt)
    assert len(list(directory.glob("*.mp4"))) == 2
    assert not errors


def test_fullscreen_zoom_pan_and_reset(window):
    import numpy as np
    from PySide6.QtCore import Qt, QPoint

    qt, w, errors = window
    view = w.review_view
    frame = np.zeros((180, 320, 3), np.uint8)
    frame[:, :80] = (0, 0, 255)
    view.set_frame(frame)
    w.activateWindow()
    view.setFocus()
    qt.processEvents()
    QTest.keyClick(view, Qt.Key.Key_Z)
    assert view.zoom == 1
    w.toggle_picture_fullscreen()
    wait_for(w.isFullScreen, qt)
    qt.processEvents()

    def left_red():
        image = view.pixmap().toImage()
        return image.pixelColor(5, image.height() // 2).red()

    assert left_red() == 255
    QTest.keyClick(view, Qt.Key.Key_Z)
    assert view.zoom == 2 and left_red() == 0
    start = QPoint(10, view.height() // 2)
    end = QPoint(view.width() - 10, start.y())
    QTest.mousePress(view, Qt.MouseButton.LeftButton, pos=start)
    QTest.mouseMove(view, end)
    QTest.mouseRelease(view, Qt.MouseButton.LeftButton, pos=end)
    assert left_red() == 255 and view._center == (.25, .5)
    view.set_frame(frame.copy())
    assert left_red() == 255 and view._original.width() == 320
    QTest.keyClick(view, Qt.Key.Key_Z)
    assert view.zoom == 4
    QTest.keyClick(view, Qt.Key.Key_Z)
    assert view.zoom == 1 and view._center == (.5, .5)
    QTest.keyClick(view, Qt.Key.Key_Z)
    assert view.zoom == 2 and left_red() == 0
    QTest.keyClick(view, Qt.Key.Key_Escape)
    qt.processEvents()
    assert view.zoom == 1 and left_red() == 255
    w.clip_name.setFocus()
    QTest.keyClicks(w.clip_name, "Zoom")
    assert w.clip_name.text() == "Zoom" and not errors


def test_fullscreen_buttons_and_hide_restore_shared_panel(window):
    from PySide6.QtCore import Qt

    qt, w, errors = window
    connect_record(qt, w)
    panel = w.replay_controls
    normal = w.centralWidget()
    index = normal.layout().indexOf(panel)
    w.toggle_picture_fullscreen()
    wait_for(lambda: w.isFullScreen() and panel.isVisible(), qt)
    assert w.timeline.isVisible() and w.exit_button.isVisible()
    assert w.angle_buttons[0].isChecked()
    w.play_button.click()
    assert not w.transport.live and not w.transport.playing
    w.timeline.setValue(3)
    w.review_buttons[4].click()
    assert w.transport.index == 4
    w.speed.setCurrentIndex(w.speed.findData(.5))
    assert w.transport.speed == .5
    position = w.transport.position
    w.angle_buttons[1].click()
    assert w.store is w.stores[1] and w.transport.position == position
    w.zoom_button.click()
    assert w.review_view.zoom == 2

    w.hide_controls_button.click()
    qt.processEvents()
    assert not panel.isVisible() and w.review_view.size() == w.centralWidget().size()
    assert w.review_view.zoom == 2 and w.transport.position == position
    QTest.keyClick(w.review_view, Qt.Key.Key_H)
    assert panel.isVisible()
    QTest.mouseClick(w.review_view, Qt.MouseButton.RightButton)
    assert not panel.isVisible()
    QTest.mouseClick(w.review_view, Qt.MouseButton.RightButton)
    assert w.live_button.isVisible()
    w.live_button.click()
    assert w.transport.live and w.recording
    w.exit_button.click()
    wait_for(lambda: not w.isFullScreen(), qt)
    assert panel.isVisible() and not w.fullscreen_actions.isVisible()
    assert normal.layout().indexOf(panel) == index and w.speed.currentData() == .5

    # Esc must restore the normal controls even if the user hid the panel.
    w.toggle_picture_fullscreen()
    wait_for(w.isFullScreen, qt)
    QTest.keyClick(w.review_view, Qt.Key.Key_H)
    assert not panel.isVisible()
    QTest.keyClick(w.review_view, Qt.Key.Key_Escape)
    wait_for(lambda: not w.isFullScreen(), qt)
    assert panel.isVisible() and w.sync_label.isVisible() and not errors


def test_application_icon_has_small_and_large_sizes(window):
    qt, w, _ = window
    sizes = {size.width() for size in qt.windowIcon().availableSizes()}
    assert {16, 32, 48, 256} <= sizes
    for side in sizes:
        image = w.windowIcon().pixmap(side, side).toImage()
        assert not image.isNull() and image.hasAlphaChannel()
        assert image.pixelColor(side // 2, side // 2).alpha() == 255


def test_webp_follows_live_by_default_and_migrates_old_delay(window):
    qt, w, errors = window
    settings = w.settings
    settings.setValue("recording/codec", "webp")
    assert gui.RecordingPreferences.load(settings).delay == 0
    settings.setValue("recording/webpDelay", 4)
    assert gui.RecordingPreferences.load(settings).delay == 4
    settings.setValue("recording/webpDelay", 2)
    w.preferences = gui.RecordingPreferences.load(settings)
    assert w.preferences.delay == 0
    connect_record(qt, w)
    assert w.transport.live and w.transport.live_delay == 0
    assert not w.delay_button.isVisible() and not errors


@pytest.mark.parametrize("codec", ["h264", "h264rgb"])
def test_flv_record_switch_and_export_without_added_delay(window, tmp_path, monkeypatch, codec):
    from PySide6.QtCore import QTimer

    qt, w, errors = window

    def choose_video():
        dialog = qt.activeModalWidget()
        dialog.codec.setCurrentIndex(dialog.codec.findData(codec))
        dialog.accept()

    QTimer.singleShot(0, choose_video)
    w.settings_button.click()
    assert gui.RecordingPreferences.load(w.settings).codec == codec
    connect_record(qt, w)
    assert w.transport.live and w.transport.live_delay == 0
    assert not w.delay_button.isVisible() and not w.settings_button.isEnabled()
    assert all(s.path.suffix == ".flv" for s in w.stores)
    w.seek(3)
    w.set_in()
    w.select_angle(1)
    assert w.transport.position == w.mark_in
    w.seek(11)
    w.set_out()
    w.create_marked()
    w.export_angles.setCurrentIndex(w.export_angles.count() - 1)
    out = tmp_path / "exports"
    monkeypatch.setattr(gui.QFileDialog, "getExistingDirectory", lambda *args: str(out))
    w.export_selected()
    w.go_live()
    wait_for(lambda: w.export_job is None, qt)
    assert w.recording and len(list(out.glob("*.mp4"))) == 2
    assert w.review_view._original.size().toTuple() == (1280, 720)
    w.stop_recording()
    directory = w.session_path
    monkeypatch.setattr(gui.QFileDialog, "getExistingDirectory", lambda *args: str(directory))
    w.open_saved()
    wait_for(lambda: w.load_job is None, qt)
    assert len(w.stores) == 2 and len(w.book.clips) == 1
    w.review_clip()
    assert w.transport.position == w.book.clips[0].start
    assert not errors


@pytest.mark.parametrize("codec", ["jpeg", "h264", "h264rgb", "webp"])
def test_shared_replay_delay_for_all_recording_formats(window, codec):
    from PySide6.QtCore import QTimer

    qt, w, errors = window
    # Before upgrading, a saved manual WebP delay had no effect on JPEG.
    w.settings.setValue("recording/codec", "jpeg")
    w.settings.setValue("recording/manualWebpDelay", 5)
    assert gui.RecordingPreferences.load(w.settings).delay == 0

    def choose_delay():
        dialog = qt.activeModalWidget()
        dialog.codec.setCurrentIndex(dialog.codec.findData(codec))
        if dialog.delay.isVisible():
            dialog.delay.setValue(1)
        dialog.accept()

    QTimer.singleShot(0, choose_delay)
    w.settings_button.click()
    saved = gui.RecordingPreferences.load(w.settings)
    assert saved.codec == codec and saved.delay == 1
    connect_record(qt, w)
    wait_for(lambda: w.transport.position > .1, qt)
    assert w.transport.live_delay == 1 and w.delay_button.isVisible()
    w.select_angle(1)
    assert w.transport.live and w.transport.live_delay == 1
    w.live_button.click()
    assert w.transport.live_delay == 0
    w.delay_button.click()
    assert w.transport.live_delay == 1
    w.stop_recording()
    assert not w.transport.live and not errors


def test_original_webp_resolution_persists_and_records_both_angles(window):
    import json
    from PySide6.QtCore import QTimer
    from judo_replay.storage import open_session_tracks

    qt, w, errors = window

    def choose_original():
        dialog = qt.activeModalWidget()
        dialog.codec.setCurrentIndex(dialog.codec.findData("webp"))
        dialog.resolution.setCurrentIndex(dialog.resolution.findData(0))
        dialog.quality.setValue(80)
        dialog.accept()

    QTimer.singleShot(0, choose_original)
    w.settings_button.click()
    saved = gui.RecordingPreferences.load(w.settings)
    assert saved == w.preferences == gui.RecordingPreferences("webp", 80, 0, None)
    dialog = gui.SettingsDialog(w, saved)
    assert dialog.resolution.currentText() == "Original"
    assert dialog.form.isRowVisible(dialog.resolution)
    dialog.codec.setCurrentIndex(dialog.codec.findData("jpeg"))
    assert not dialog.form.isRowVisible(dialog.resolution)
    assert dialog.form.isRowVisible(dialog.delay)
    dialog.deleteLater()

    connect_record(qt, w)
    w.stop_recording()
    manifest = json.loads((w.session_path / "session.json").read_text())
    assert manifest["recording"] == {"codec": "webp", "quality": 80, "max_edge": None}
    reopened = open_session_tracks(w.session_path)
    try:
        assert len(reopened) == 2
        for store in reopened:
            assert store.read(0)[8:12] == b"WEBP"
            assert store.read_frame(0).shape == (720, 1280, 3)
    finally:
        for store in reopened:
            store.close()
    assert not errors


def test_hardware_check_on_two_connected_previews_preserves_saved_session(window, tmp_path):
    qt, w, errors = window
    connect_record(qt, w)
    assert not w.hardware_button.isEnabled()
    w.stop_recording()
    original = w.session_path
    frame_counts = [len(store) for store in w.stores]
    w.hardware_button.click()
    dialog = w.hardware_dialog
    assert not w.record_button.isEnabled() and not w.settings_button.isEnabled()
    dialog.run_button.click()
    assert not dialog.apply_button.isEnabled()
    w.toggle_recording()
    assert not w.recording
    wait_for(lambda: dialog.job is None, qt, timeout=25)
    assert dialog.inputs.text().count("1280 × 720") == 2
    assert dialog.inputs.text().count("fps") == 2
    for cells in dialog.rows.values():
        assert "%" in cells[1].text()
        assert all(cell.text().endswith(("GB", "MB")) for cell in cells[2:5])
    dialog.close_button.click()
    assert w.hardware_dialog is None and w.record_button.isEnabled()
    assert w.session_path == original and w.preferences == gui.RecordingPreferences()
    assert [len(store) for store in w.stores] == frame_counts
    assert not list(tmp_path.glob(".tatami-check-*")) and not errors


def test_hardware_demo_applies_only_the_recommended_codec(window, monkeypatch):
    from judo_replay import hardware_dialog
    from judo_replay.hardware import Report, Trial

    qt, w, errors = window
    w.apply_preferences(gui.RecordingPreferences("webp", 80, 5, None))
    runs = []

    def benchmark(root, workers, count, profiles, cancel, progress):
        assert root == w.root and not workers and count == 1
        assert profiles[-1] == w.preferences.recording_format
        runs.append(True)
        load = .90 if len(runs) == 2 else .5
        return Report((((1280, 720), 30, True),), (
            Trial("h264", (2.5e9,), load), Trial("webp", error="Cannot decode")), 2e9)

    monkeypatch.setattr(hardware_dialog, "run_check", benchmark)
    w.hardware_button.click()
    dialog = w.hardware_dialog
    assert "demo" in dialog.run_button.text()
    for attempt in range(3):
        dialog.run_button.click()
        wait_for(lambda: dialog.job is None, qt)
        assert gui.RecordingPreferences.load(w.settings).codec == "webp"
        assert "Cannot decode" in dialog.detail.text()
        if attempt == 1:
            assert not dialog.apply_button.isEnabled() and dialog.recommended is None
            assert "No format" in dialog.status.text()
        else:
            assert "2.50 GB per hour" in dialog.status.text()
            assert "Less than an hour" in dialog.detail.text()
            assert dialog.rows["h264"][-1].text() == "48 min"
    dialog.apply_button.click()
    assert w.hardware_dialog is None and not errors
    assert gui.RecordingPreferences.load(w.settings) == w.preferences == gui.RecordingPreferences("h264", 80, 5, None)


@pytest.mark.parametrize("shutdown", [False, True])
def test_cancel_hardware_demo_and_wait_for_cleanup(window, tmp_path, shutdown):
    qt, w, errors = window
    w.hardware_button.click()
    dialog = w.hardware_dialog
    dialog.run_button.click()
    job = dialog.job
    if shutdown:
        w.close()
    else:
        dialog.close_button.click()
    wait_for(lambda: w.hardware_dialog is None and (not shutdown or not w.isVisible()), qt)
    assert job.done.is_set() and not list(tmp_path.glob(".tatami-check-*"))
    assert w.preferences == gui.RecordingPreferences() and not errors


def test_hardware_encoder_settings_and_cpu_fallback(window, monkeypatch):
    from PySide6.QtCore import QTimer
    from judo_replay import video

    qt, w, errors = window
    encoder_visibility = []

    def configure():
        dialog = qt.activeModalWidget()
        encoder_visibility.append(dialog.encoder.isVisible())
        dialog.codec.setCurrentIndex(dialog.codec.findData("jpeg"))
        encoder_visibility.append(dialog.encoder.isVisible())
        dialog.codec.setCurrentIndex(dialog.codec.findData("h264"))
        encoder_visibility.append(dialog.encoder.isVisible())
        dialog.encoder.setCurrentIndex(dialog.encoder.findData("h264_nvenc"))
        dialog.accept()

    QTimer.singleShot(0, configure)
    w.settings_button.click()
    assert encoder_visibility == [True, False, True]
    assert gui.RecordingPreferences.load(w.settings).encoder == "h264_nvenc"
    assert "NVIDIA" in w.format_label.text()
    probe = video.probe_encoders

    def unavailable(profile, sizes):
        if profile.encoder == "h264_nvenc":
            raise OSError("Missing driver")
        probe(profile, sizes)

    monkeypatch.setattr(video, "probe_encoders", unavailable)
    connect_record(qt, w)
    assert "CPU fallback" in w.format_label.text() and not errors
    assert all(s.profile == video.H264 for s in w.stores)
    w.stop_recording()
    assert "NVIDIA" in w.format_label.text()


def test_live_storage_and_configurable_warning(window, monkeypatch):
    from types import SimpleNamespace
    from PySide6.QtCore import QTimer
    from judo_replay import capture

    qt, w, errors = window

    def choose_warning():
        dialog = qt.activeModalWidget()
        dialog.warning.setValue(5)
        dialog.codec.setCurrentIndex(dialog.codec.findData("h264"))
        dialog.accept()

    QTimer.singleShot(0, choose_warning)
    w.settings_button.click()
    assert gui.RecordingPreferences.load(w.settings).warning_minutes == 5
    remaining = capture.CaptureSettings.minimum_free_bytes + 100000
    monkeypatch.setattr(capture, "shutil", SimpleNamespace(
        disk_usage=lambda path: SimpleNamespace(free=remaining)))
    connect_record(qt, w)
    w.toggle_picture_fullscreen()
    wait_for(lambda: w._storage_warning, qt)
    assert w.space_label.isVisible() and "LOW SPACE" in w.space_label.text()
    assert "free" in w.space_label.text() and "/h" in w.space_label.text()
    assert "<1 min" in w.space_label.text()
    assert all(worker.meter.reading.bytes_per_second > 0 for worker in w.workers)
    assert w.recording and not errors
    remaining = 10**12
    wait_for(lambda: not w._storage_warning, qt)
    assert "LOW SPACE" not in w.space_label.text()
    w.exit_picture_fullscreen()
    w.stop_recording()
    assert not w.space_label.isVisible()
    w.apply_preferences(gui.RecordingPreferences(warning_minutes=0))
    remaining = capture.CaptureSettings.minimum_free_bytes + 100000
    w.record_button.click()
    wait_for(lambda: w.recording, qt)
    assert "Measuring" in w.space_label.text()
    wait_for(lambda: "/h" in w.space_label.text(), qt)
    assert not w._storage_warning and "<1 min" in w.space_label.text()
    w.stop_recording()
    assert not errors


def test_side_by_side_tracks_one_clock_and_independent_zoom(window, tmp_path):
    import numpy as np
    from PySide6.QtCore import Qt
    from judo_replay.capture import JPEG
    from judo_replay.storage import create_session_tracks

    qt, w, errors = window
    assert not w.split_button.isEnabled()
    directory, tracks = create_session_tracks(tmp_path, ["one", "two"])
    for i, times in enumerate(([0, .1, .2, .3, .4, .5], [0, .18, .39, .5])):
        for j, t in enumerate(times):
            if i == 1 and j == 2:
                tracks[i].mark_disconnect(1)
            tracks[i].append(JPEG.encode(np.full((60, 120, 3), (30+j*25, 50, 80), np.uint8)), t)
        tracks[i].finish()
    w._attach(directory, tracks, ClipBook(directory))
    w.tick()
    w.activateWindow()
    w.seek(1)
    w.review_view.setFocus()
    qt.processEvents()
    QTest.keyClick(w.review_view, Qt.Key.Key_S)
    qt.processEvents()
    left, right = w.review_views
    assert left.isVisible() and right.isVisible() and abs(left.width()-right.width()) <= 1
    assert w.transport.position == .1 and w._last_review == [1, 1]
    assert "+80 ms" in w.view_badges[1].text()
    w.step(1)
    w.tick_review()
    assert w.transport.position == .2 and "offline" in right.text()
    assert left._original is not None
    w.seek(4)
    w.tick_review()
    assert w._last_review == [4, 2]
    w.toggle_picture_fullscreen()
    qt.processEvents()
    QTest.keyClick(left, Qt.Key.Key_Z)
    QTest.mouseClick(right, Qt.MouseButton.LeftButton)
    assert w.store is tracks[1] and w.transport.position == .4
    assert left.zoom == 2 and right.zoom == 1
    w.zoom_button.click()
    w.zoom_button.click()
    assert right.zoom == 4 and left.zoom == 2
    w.set_in()
    assert w.mark_in == .4
    w.fullscreen_split.click()
    assert not left.isVisible() and right.isVisible()
    w.fullscreen_split.click()
    w.exit_picture_fullscreen()
    assert left.isVisible() and right.isVisible()
    assert left.zoom == right.zoom == 1
    directory, single = create_session_tracks(tmp_path, ["single"])
    w._attach(directory, single, ClipBook(directory))
    w.tick()
    assert not w.split_button.isChecked() and not w.split_button.isEnabled()
    assert left.isVisible() and not right.isVisible()
    assert not errors


def test_native_camera_names_live_replay_and_fullscreen(window, monkeypatch):
    from judo_replay import capture
    from judo_replay.storage import open_session_tracks

    qt, w, errors = window
    name = "USB capture & video " * 3
    name = name.strip()
    devices = {7: gui.Camera(7, name, "device-a"), 3: gui.Camera(3, name, "device-b")}
    monkeypatch.setattr(gui, "camera_devices", lambda: devices)
    monkeypatch.setattr(gui, "discover_cameras", lambda: [(3, "640 × 360"), (7, "640 × 360")])
    w.scan_button.click()
    wait_for(lambda: w.scan_job is None, qt)
    assert w.sources.currentData() == 3 and name in w.sources.currentText()
    assert "#3" in w.sources.currentText()
    w.sources2.setCurrentIndex(w.sources2.findData(7))
    assert "#7" in w.sources2.currentText() and name in w.live_titles[1].toolTip()
    # Keep the source indices during setup and use synthetic frames for capture.
    class Camera:
        def __init__(self, source):
            self.frame = capture.demo_frame(0, 1 if source == 3 else 2)

        def isOpened(self):
            return True

        def set(self, *args):
            pass

        def read(self):
            time.sleep(.025)
            return True, self.frame

        def release(self):
            pass

    monkeypatch.setattr(capture, "open_camera", Camera)
    w.connect_button.click()
    wait_for(lambda: w.record_button.isEnabled(), qt)
    w.record_button.click()
    wait_for(lambda: w.recording and all(len(s) >= 5 for s in w.stores), qt)
    w.split_button.click()
    assert w.angles.currentText() == f"1 · {name}" and name in w.export_angles.itemText(1)
    assert w.view_badges[1].text().startswith("2 · USB capture")
    w.toggle_picture_fullscreen()
    QTest.qWait(120)
    assert w.isFullScreen() and w.width() <= w.screen().geometry().width()
    assert name in w.angle_buttons[1].toolTip()
    w.exit_picture_fullscreen()
    w.stop_recording()
    saved = open_session_tracks(w.session_path)
    try:
        assert [s.camera_name for s in saved] == [name, name] and not errors
    finally:
        for store in saved:
            store.close()


def rename_input(qt, window, index, name, *, save=True):
    from PySide6.QtCore import QTimer

    def edit():
        dialog = qt.activeModalWidget()
        dialog.setTextValue(name)
        if save:
            dialog.accept()
        else:
            dialog.reject()

    wait_for(lambda: window.rename_buttons[index].isEnabled(), qt)
    QTimer.singleShot(0, edit)
    window.rename_buttons[index].click()


def test_alias_tracks_device_when_identical_cameras_change_indices(window):
    qt, w, errors = window
    assert not w.rename_buttons[1].isEnabled()
    found = [(0, "1920 × 1080"), (1, "1280 × 720")]
    w.populate_sources(found, {0: gui.Camera(0, "USB Camera", "first"),
                               1: gui.Camera(1, "USB Camera", "second")})
    w.sources2.setCurrentIndex(w.sources2.findData(1))
    rename_input(qt, w, 0, "  Levá  strana  ")
    rename_input(qt, w, 1, "Pravá strana")
    assert w.sources.currentText().startswith("Levá strana · USB Camera")
    assert w.sources2.currentText().startswith("Pravá strana · USB Camera")
    assert "Levá strana" in w.live_titles[0].text()
    assert "Pravá strana" in w.live_titles[1].text()
    assert w.sources.currentData() == 0 and w.sources2.currentData() == 1
    w.settings = gui.QSettings(w.settings.fileName(), gui.QSettings.Format.IniFormat)
    w.populate_sources(found, {0: gui.Camera(0, "USB Camera", "second"),
                               1: gui.Camera(1, "USB Camera", "first")})
    assert w.sources.currentText().startswith("Pravá strana")
    w.sources2.setCurrentIndex(w.sources2.findData(1))
    assert w.sources2.currentText().startswith("Levá strana")
    rename_input(qt, w, 0, "New name", save=False)
    assert w.input_name(0) == "Pravá strana"
    rename_input(qt, w, 0, "  ")
    assert w.input_name(0) == "USB Camera" and not w.settings.contains(w.cameras[0].settings_key)
    assert w.input_name(1) == "Levá strana" and not errors


def test_alias_is_saved_with_session_and_independent_of_live_inputs(window, monkeypatch):
    import json

    qt, w, errors = window
    rename_input(qt, w, 0, "Left side")
    w.sources2.setCurrentIndex(w.sources2.findData("demo-2"))
    rename_input(qt, w, 1, "Technical table")
    connect_record(qt, w)
    assert all(not b.isEnabled() for b in w.rename_buttons)
    assert "Left side" in w.angles.currentText()
    w.split_button.click()
    assert "Technical table" in w.view_badges[1].text()
    assert "Technical table" in w.export_angles.itemText(1)
    folder = w.session_path
    tracks = json.loads((folder / "session.json").read_text())["tracks"]
    assert tracks[0]["name"] == "Left side" and tracks[0]["source"].startswith("Demo angle 1")
    assert tracks[1]["name"] == "Technical table"
    w.stop_recording()
    rename_input(qt, w, 0, "Changed")
    assert "Changed" in w.live_titles[0].text() and "Left side" in w.angles.currentText()
    monkeypatch.setattr(gui.QFileDialog, "getExistingDirectory", lambda *args: str(folder))
    w.open_saved()
    wait_for(lambda: w.load_job is None, qt)
    assert "Left side" in w.angles.currentText()
    assert "Technical table" in w.angle_buttons[1].toolTip() and not errors


def test_manual_camera_index_can_be_named(window, monkeypatch):
    qt, w, errors = window
    monkeypatch.setattr(gui.QInputDialog, "getInt", lambda *args: (17, True))
    w.add_index()
    w.sources.setCurrentIndex(w.sources.findData(17))
    rename_input(qt, w, 0, "Backup")
    assert w.sources.currentText().startswith("Backup · Camera 17")
    assert w.sources2.itemText(w.sources2.findData(17)) == w.sources.currentText()
    assert not errors


def test_custom_shortcuts_save_validate_disable_and_restore(window):
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtGui import QKeySequence
    from judo_replay.shortcuts import DEFAULT_KEYS, load_keys

    qt, w, errors = window
    def configure():
        dialog = qt.activeModalWidget()
        dialog.tabs.setCurrentWidget(dialog.shortcuts)
        fields = dialog.shortcuts.fields
        fields["split"].setKeySequence(QKeySequence("F8"))
        fields["next"].setKeySequence(QKeySequence("Ctrl+J"))
        fields["fullscreen"].setKeySequence(QKeySequence("V"))
        fields["zoom"].setKeySequence(QKeySequence("P"))
        fields["previous"].clear()
        dialog.accept()

    QTimer.singleShot(0, configure)
    w.settings_button.click()
    assert load_keys(w.settings) == w.bindings
    assert "[F8]" in w.split_button.text() and "[P]" in w.zoom_button.text()
    dialog = gui.SettingsDialog(w, w.preferences, w.bindings)
    dialog.shortcuts.fields["play"].setKeySequence(QKeySequence("F8"))
    dialog.accept()
    assert not dialog.result() and "F8" in dialog.shortcuts.message.text()
    dialog.shortcuts.restore()
    assert dialog.shortcuts.values() == DEFAULT_KEYS
    dialog.reject()
    assert w.bindings["split"] == "F8"
    w.activateWindow()
    w.clip_name.setFocus()
    qt.processEvents()
    QTest.keyClicks(w.clip_name, "VSP")
    assert w.clip_name.text() == "VSP" and not w.isFullScreen()
    connect_record(qt, w)
    w.review_view.setFocus()
    w.seek(3)
    qt.processEvents()
    QTest.keyClick(w.review_view, Qt.Key.Key_Left)
    QTest.keyClick(w.review_view, Qt.Key.Key_Right)
    assert w.transport.index == 3
    QTest.keyClick(w.review_view, Qt.Key.Key_J, Qt.KeyboardModifier.ControlModifier)
    assert w.transport.index == 4
    QTest.keyClick(w.review_view, Qt.Key.Key_F8)
    QTest.keyClick(w.review_view, Qt.Key.Key_V)
    assert w.isFullScreen() and w.split_button.isChecked()
    QTest.keyClick(w.review_view, Qt.Key.Key_P)
    assert w.review_view.zoom == 2 and not errors
