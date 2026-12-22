"""Start an installed or extracted copy and keep portable data beside the launcher."""
from datetime import datetime
import os
from pathlib import Path
import sys
import traceback

root = Path(__file__).resolve().parents[1]
portable_data = root / 'Data' if (root / 'portable.flag').is_file() else None
data = portable_data or Path(os.environ.get('LOCALAPPDATA', Path.home()/'AppData'/'Local'))/'TatamiReplay'
log_path = data/'logs'/'startup.log'
try:
    log_path.parent.mkdir(parents=True,exist_ok=True)
    if log_path.exists() and log_path.stat().st_size>5*1024*1024:
        log_path.replace(log_path.with_name('startup.previous.log'))
    sys.stdout=sys.stderr=log_path.open('a',encoding='utf-8',buffering=1)
    print('\nTatami Replay',datetime.now().isoformat())
except OSError:
    if portable_data is not None:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None,
            f'Cannot write to {data}. Extract the entire portable ZIP to a writable folder.',
            'Tatami Replay', 0x10)
        raise SystemExit(1)
try:
    from judo_replay.app import main
    main(portable_data=portable_data)
except SystemExit:
    raise
except Exception:
    traceback.print_exc()
    import ctypes
    ctypes.windll.user32.MessageBoxW(None,f'Tatami Replay could not start.\n\nSee {log_path}', 'Tatami Replay',0x10)
    raise SystemExit(1)
