import os
import sys
import time
import threading
import traceback
import faulthandler

LOG = os.path.join(os.path.expanduser("~"), ".photo_viewer_crash.log")
_fh = None
_seen = set()


def _write(text):
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {text}\n")
    except Exception:
        pass


def _log_once(text):
    key = text[-600:]
    if key in _seen or len(_seen) > 60:
        return
    _seen.add(key)
    _write(text)


def install(root=None):
    """오류와 갑작스러운 종료(네이티브 충돌)를 홈 폴더의 .photo_viewer_crash.log에 기록"""
    global _fh
    try:
        if os.path.exists(LOG) and os.path.getsize(LOG) > 1_000_000:
            os.remove(LOG)
        _fh = open(LOG, "a", encoding="utf-8")
        _fh.write(f"\n=== 시작 {time.strftime('%Y-%m-%d %H:%M:%S')} ===\n")
        _fh.flush()
        faulthandler.enable(file=_fh, all_threads=True)
    except Exception:
        pass

    old_hook = sys.excepthook

    def hook(t, v, tb):
        _log_once("처리되지 않은 오류\n" + "".join(traceback.format_exception(t, v, tb)))
        try:
            old_hook(t, v, tb)
        except Exception:
            pass

    sys.excepthook = hook

    def thook(args):
        _log_once(f"스레드 오류 ({getattr(args.thread, 'name', '?')})\n"
                  + "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))

    threading.excepthook = thook

    if root is not None:
        def cb(t, v, tb):
            _log_once("화면 처리 중 오류\n" + "".join(traceback.format_exception(t, v, tb)))
            if sys.stderr is not None:
                traceback.print_exception(t, v, tb)

        root.report_callback_exception = cb
