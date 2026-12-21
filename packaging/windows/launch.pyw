"""Windowed application entry, with startup errors saved outside the install tree."""
from datetime import datetime
import os
from pathlib import Path
import sys
import traceback

log_path=Path(os.environ.get('LOCALAPPDATA',Path.home()/'AppData'/'Local'))/'TatamiReplay'/'logs'/'startup.log'
try:
    log_path.parent.mkdir(parents=True,exist_ok=True)
    if log_path.exists() and log_path.stat().st_size>5*1024*1024:
        log_path.replace(log_path.with_name('startup.previous.log'))
    sys.stdout=sys.stderr=log_path.open('a',encoding='utf-8',buffering=1)
    print('\nTatami Replay',datetime.now().isoformat())
except OSError:
    pass
try:
    from judo_replay.app import main
    main()
except SystemExit:
    raise
except Exception:
    traceback.print_exc()
    import ctypes
    ctypes.windll.user32.MessageBoxW(None,f'Tatami Replay could not start.\n\nSee {log_path}', 'Tatami Replay',0x10)
    raise SystemExit(1)
