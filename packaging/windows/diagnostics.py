"""Check the installed runtime with synthetic footage; no camera is accessed."""
import argparse
from dataclasses import asdict, replace
import json
import os
from pathlib import Path
import sys
import tempfile
import traceback


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',type=Path);args=p.parse_args()
    os.environ['QT_QPA_PLATFORM']='offscreen'
    result={'python':sys.version,'passed':False}
    try:
        import av
        import cv2
        import cv2_enumerate_cameras
        import numpy as np
        from PySide6.QtWidgets import QApplication,QLabel
        from judo_replay.storage import create_session_tracks,open_session_tracks
        from judo_replay.clips import range_clip
        from judo_replay.video import H264, LOSSLESS, prepare_recording
        from judo_replay.export import ExportJob,TrackSnapshot
        app=QApplication([]);label=QLabel('Tatami Replay diagnostics');label.show();app.processEvents()
        assert not label.grab().isNull()
        result.update(qt_widgets=True,pyav=av.__version__,opencv=cv2.__version__,numpy=np.__version__,encoders={})
        result['camera_enumeration'] = cv2_enumerate_cameras.__version__
        result['h264_auto_two_720p_inputs'] = prepare_recording(
            replace(H264, encoder='auto'), [(1280, 720)] * 2).encoder
        with tempfile.TemporaryDirectory(prefix='TatamiReplay-check-') as folder:
            for profile in (H264, LOSSLESS):
                profile.check_support()
                path, (video,) = create_session_tracks(folder, ['test'], recording=asdict(profile))
                try:
                    image = np.random.default_rng(42).integers(0, 256, (48, 64, 3), np.uint8)
                    video.append(image, 0)
                    assert video.read_frame(0).shape == image.shape
                finally:
                    video.close()
                loaded, = open_session_tracks(path)
                try:
                    decoded = loaded.read_frame(0)
                    if profile == LOSSLESS:
                        np.testing.assert_array_equal(decoded, image)
                    result['encoders'][profile.codec] = {'passed': decoded.shape == image.shape}
                finally:
                    loaded.close()
            path,stores=create_session_tracks(Path(folder),['test one','test two'])
            try:
                for store in stores:
                    for i in range(6):
                        ok,data=cv2.imencode('.jpg',np.full((48,64,3),i*30,np.uint8));assert ok
                        store.append(data.tobytes(),i/10)
                for kind in ('mp4','avi'):
                    job=ExportJob(range_clip('Runtime check',0,.5,0,(0,.5)),
                        [TrackSnapshot.capture(s,i) for i,s in enumerate(stores)],Path(folder)/kind,10,kind)
                    job.start();job.join(60)
                    if not job.done.is_set():
                        job.cancel.set();raise RuntimeError('Export timed out')
                    result['encoders'][kind]={'passed':not job.error and len(job.outputs)==2,'error':job.error}
                    assert not job.error,job.error
            finally:
                for store in stores:store.close()
            loaded=open_session_tracks(path)
            result['two_tracks']=len(loaded)==2 and all(len(s)==6 for s in loaded)
            for store in loaded:store.close()
        label.close();result['passed']=result['two_tracks'] and all(v['passed'] for v in result['encoders'].values())
    except Exception:
        result['error']=traceback.format_exc()
    text=json.dumps(result,indent=2);print(text)
    if args.output:
        args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(text,encoding='utf-8')
    return 0 if result['passed'] else 1


if __name__=='__main__':raise SystemExit(main())
