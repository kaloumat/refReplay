from dataclasses import replace
import json
import threading
import cv2
import numpy as np
import pytest
from judo_replay.clips import ClipBook, centered_clip, range_clip
from judo_replay.export import ExportJob, TrackSnapshot, nearest, sample_times, publish
from judo_replay.storage import create_session_tracks


@pytest.fixture
def footage(tmp_path):
    path,stores=create_session_tracks(tmp_path,['one','two'])
    for angle,s in enumerate(stores):
        for i,t in enumerate([0.,.1,.4,.8,1.]):
            image=np.full((48,64,3),20+i*45+angle*5,np.uint8)
            ok,jpeg=cv2.imencode('.jpg',image)
            assert ok
            s.append(jpeg.tobytes(),t)
    yield path,stores
    for s in stores:s.close()


def test_in_out_validation_and_persistence(footage):
    path,stores=footage
    book=ClipBook(path)
    clip=range_clip('Action',.1,.8,0,(0,1))
    book.add(clip)
    loaded=ClipBook.load(path)
    assert loaded.clips==[clip] and clip.status(stores,False)=='Ready'
    loaded.remove(clip.id)
    assert ClipBook.load(path).clips==[]
    for a,b in [(.8,.1),(.2,.2),(float('nan'),.2)]:
        with pytest.raises(ValueError):range_clip('bad',a,b,0,(0,1))


def test_centered_split_boundaries_and_future(footage):
    path,stores=footage
    c=centered_clip('Centered',.5,.4,0,(0,1),False)
    assert c.start==pytest.approx(.3) and c.end==pytest.approx(.7)
    early=centered_clip('Early',.1,.6,0,(0,1),False)
    assert early.start==0 and early.end==pytest.approx(.4)
    pending=centered_clip('Pending',1.,.8,0,(0,1),True)
    assert pending.start==pytest.approx(.6) and pending.end==pytest.approx(1.4)
    assert pending.status(stores,True)=='Waiting'
    book=ClipBook(path);book.add(pending)
    book.finalize(stores)
    assert book.clips[0].end==1 and 'recording ended' in book.clips[0].note
    assert book.clips[0].status(stores,False)=='Ready'
    assert ClipBook.load(path).clips==book.clips


def test_pending_becomes_ready_when_future_frames_arrive(footage):
    path,stores=footage
    c=centered_clip('After',1,.4,0,(0,1),True)
    assert c.status(stores,True)=='Waiting'
    stores[0].append(stores[0].read(4),1.3)
    assert c.status(stores,True)=='Ready'


def test_reopen_without_clips_and_corrupt_metadata_guard(footage):
    path,_=footage
    assert ClipBook.load(path).clips==[]
    p=path/'clips.json'
    p.write_text('{"format_version": 99,"clips": []}')
    with pytest.raises(ValueError):ClipBook.load(path)
    assert '99' in p.read_text()


def test_sampling_preserves_elapsed_time_and_half_open_out():
    assert list(sample_times(.1,.9,10))==pytest.approx([.1,.2,.3,.4,.5,.6,.7,.8])
    assert [nearest((0.,.1,.4,.8),t) for t in (0,.2,.3,.6,1)]==[0,1,2,2,3]
    with pytest.raises(ValueError):list(sample_times(1,0,30))


@pytest.mark.parametrize('container',['mp4','avi'])
def test_real_export_reopens_with_correct_duration_and_frame_content(footage,tmp_path,container):
    _,stores=footage
    clip=range_clip('Score / throw',0,.8,0,(0,1))
    job=ExportJob(clip,[TrackSnapshot.capture(stores[0],0)],tmp_path/'exports',10,container)
    job.start();job.join(10)
    assert job.done.is_set() and job.error is None
    assert job.progress==100 and len(job.outputs)==1
    cap=cv2.VideoCapture(str(job.outputs[0]))
    frames=[]
    while True:
        ok,frame=cap.read()
        if not ok:break
        frames.append(frame)
    assert cap.get(cv2.CAP_PROP_FPS)==pytest.approx(10)
    cap.release()
    assert len(frames)==8
    assert all(f.shape==(48,64,3) for f in frames)
    assert abs(float(frames[0].mean())-20)<8
    assert abs(float(frames[2].mean())-65)<8  # gap held, not played too fast
    assert abs(float(frames[3].mean())-110)<8
    meta=list((tmp_path/'exports').glob('*.json'))
    assert json.loads(meta[0].read_text())['exports'][0]['duration']==.8
    assert not list((tmp_path/'exports').glob('.*.part*'))


def test_export_both_angles_with_overlap_trim_and_stable_snapshot(footage,tmp_path):
    _,stores=footage
    clip=range_clip('Pair',.1,.8,0,(0,1))
    shots=[TrackSnapshot.capture(s,i) for i,s in enumerate(stores)]
    shots[1]=replace(shots[1],times=shots[1].times[:3],entries=shots[1].entries[:3])
    # Closing GUI stores cannot invalidate independent exporter reads.
    for s in stores:s.close()
    job=ExportJob(clip,shots,tmp_path/'pair',10,'avi')
    job.start();job.join(10)
    assert job.error is None and len(job.outputs)==2
    assert job.details[1]['end']==.4 and job.details[1]['trimmed']


def test_cancellation_mid_export_removes_all_outputs(footage,tmp_path,monkeypatch):
    import judo_replay.export as export
    _,stores=footage
    clip=range_clip('Cancel',0,.8,0,(0,1))
    job=ExportJob(clip,[TrackSnapshot.capture(s,i) for i,s in enumerate(stores)],tmp_path/'cancel',30,'avi')
    original=export.read_frame
    count=0
    def cancel_during_read(*args):
        nonlocal count
        count+=1
        if count==3:job.cancel.set()
        return original(*args)
    monkeypatch.setattr(export,'read_frame',cancel_during_read)
    job.start();job.join(10)
    assert job.done.is_set() and job.cancelled
    assert not list((tmp_path/'cancel').iterdir())


def test_encoder_failure_leaves_no_partial_files(footage,tmp_path,monkeypatch):
    import judo_replay.export as export
    _,stores=footage
    class BrokenWriter:
        def __init__(self,*args):pass
        def isOpened(self):return False
        def release(self):pass
    monkeypatch.setattr(export.cv2,'VideoWriter',BrokenWriter)
    job=ExportJob(range_clip('Fail',0,.8,0,(0,1)),[TrackSnapshot.capture(stores[0],0)],tmp_path/'fail')
    job.start();job.join(10)
    assert 'encoder' in job.error and not list((tmp_path/'fail').iterdir())


def test_publication_never_overwrites(tmp_path):
    source=tmp_path/'temp';target=tmp_path/'existing'
    source.write_bytes(b'new');target.write_bytes(b'original')
    with pytest.raises(FileExistsError):publish(source,target)
    assert target.read_bytes()==b'original'


def test_changing_and_odd_resolution_export_is_padded_not_truncated(tmp_path):
    _,stores=create_session_tracks(tmp_path,['camera'])
    for t,shape in [(0,(49,65,3)),(.1,(36,48,3)),(.2,(49,65,3))]:
        ok,jpeg=cv2.imencode('.jpg',np.full(shape,180,np.uint8))
        stores[0].append(jpeg.tobytes(),t)
    clip=range_clip('Resize',0,.2,0,(0,.2))
    job=ExportJob(clip,[TrackSnapshot.capture(stores[0],0)],tmp_path/'resize',10,'avi')
    job.start();job.join(10)
    assert job.error is None and job.details[0]['frames']==2
    cap=cv2.VideoCapture(str(job.outputs[0]))
    ok,frame=cap.read();cap.release()
    assert ok and frame.shape==(50,66,3)
    stores[0].close()


def test_second_angle_failure_does_not_publish_first_angle(footage,tmp_path):
    _,stores=footage
    clip=range_clip('Pair failure',0,.8,0,(0,1))
    shots=[TrackSnapshot.capture(stores[0],0),
           TrackSnapshot(stores[1].path,(),(),1)]
    job=ExportJob(clip,shots,tmp_path/'rollback',10,'avi')
    job.start();job.join(10)
    assert job.done.is_set() and 'Angle 2' in job.error
    assert not job.outputs and not list((tmp_path/'rollback').iterdir())


def test_export_marks_camera_outage_instead_of_repeating_a_frame(footage, tmp_path):
    _, stores = footage
    store = stores[0]
    store.mark_disconnect(0)
    store.append(store.read(4), 2.)
    store.append(store.read(4), 2.2)
    clip = range_clip('Interrupted', 1., 2.2, 0, (0, 2.2))
    job = ExportJob(clip, [TrackSnapshot.capture(store, 0)], tmp_path / 'clips', 10, 'avi')
    job.run()
    assert job.error is None
    cap = cv2.VideoCapture(str(job.outputs[0]))
    try:
        frames = [cap.read()[1] for _ in range(12)]
        assert frames[0].mean() > 150 and frames[10].mean() > 150
        for frame in frames[1:10]:
            assert frame.mean() < 60 and frame.max() > 100
    finally:
        cap.release()
