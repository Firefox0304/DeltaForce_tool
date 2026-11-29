# modules/crashlog.py
"""crash_log：只有程式「出錯」時才會建立的資料夾。

- 正常執行（沒有任何錯誤）時，程式資料夾旁邊不會出現 crash_log/。
- Python 例外（啟動錯誤、網頁橋接錯誤、背景執行緒錯誤）：發生當下才建立資料夾並寫入。
- 程式直接當掉（連 Python 例外都來不及處理，例如底層元件崩潰）：faulthandler 必須事先開好檔案，
  所以先寫到系統暫存資料夾；正常結束時刪掉，若真的當掉，下次啟動發現有內容才搬進 crash_log/。
"""
import atexit
import faulthandler
import glob
import logging
import os
import sys
import tempfile
import threading
import traceback
from datetime import datetime

DIR_NAME = "crash_log"
MAX_FILES = 20            # crash_log 內最多保留幾個檔案，超過就刪最舊的
MAX_ENTRY_CHARS = 20000   # 單筆記錄最多寫入的字數
MAX_JS_REPORTS = 20       # 網頁（JavaScript）錯誤每次執行最多記錄幾筆，避免洗版
_FAULT_PREFIX = "df_redeem_fault_"

_lock = threading.Lock()
_state = {"base": None, "fault_file": None, "fault_path": None, "js_reports": 0}
_NAME = "dfredeem"


def get():
    """程式用的 logger。沒有任何輸出目的地，不會建立檔案；只是讓模組有地方可以呼叫。"""
    logger = logging.getLogger(_NAME)
    if not logger.handlers:
        logger.addHandler(logging.NullHandler())
    return logger


def set_base_dir(path):
    """指定 crash_log 所在的程式資料夾（不會建立任何東西）。"""
    _state["base"] = os.path.abspath(path)


def base_dir():
    """程式（或打包後 exe）所在的資料夾。"""
    if _state["base"]:
        return _state["base"]
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def crash_dir():
    """crash_log 資料夾的路徑（只回傳路徑，不建立）。"""
    return os.path.join(base_dir(), DIR_NAME)


def _prune(directory):
    try:
        files = [os.path.join(directory, n) for n in os.listdir(directory) if n.endswith(".log")]
        files = [(os.path.getmtime(p), p) for p in files if os.path.isfile(p)]
    except OSError:
        return
    files.sort(reverse=True)
    for _, path in files[MAX_FILES:]:
        try:
            os.remove(path)
        except OSError:
            pass


def record(title, text):
    """記錄一筆錯誤。第一次呼叫時才會建立 crash_log/。回傳寫入的檔案路徑，失敗回傳 None。"""
    text = str(text)
    if len(text) > MAX_ENTRY_CHARS:
        text = text[:MAX_ENTRY_CHARS] + "\n…（內容過長，已截斷）"
    now = datetime.now()
    try:
        with _lock:
            directory = crash_dir()
            os.makedirs(directory, exist_ok=True)
            path = os.path.join(directory, f"error_{now:%Y-%m-%d}.log")
            with open(path, "a", encoding="utf-8") as f:
                f.write(f"===== {now:%Y-%m-%d %H:%M:%S} {title} =====\n{text}\n\n")
            _prune(directory)
        return path
    except OSError:
        return None


def record_exception(title, exc=None):
    """記錄目前（或指定）的例外與堆疊。"""
    if exc is None:
        text = traceback.format_exc()
    else:
        text = "".join(traceback.format_exception(type(exc), exc, exc.__traceback__))
    return record(title, text)


def record_js_error(text):
    """網頁（JavaScript）回報的錯誤，每次執行最多記錄 MAX_JS_REPORTS 筆。"""
    with _lock:
        if _state["js_reports"] >= MAX_JS_REPORTS:
            return None
        _state["js_reports"] += 1
    return record("網頁錯誤", str(text)[:4000])


class _ErrorHandler(logging.Handler):
    """掛在 pywebview 的 logger 上：它把呼叫 Python 方法時的例外記成 ERROR，這裡轉存到 crash_log。"""

    def emit(self, record_):
        try:
            if record_.levelno >= logging.ERROR:
                text = self.format(record_)
                if record_.exc_info:
                    text += "\n" + "".join(traceback.format_exception(*record_.exc_info))
                record("pywebview 錯誤", text)
        except Exception:  # noqa: BLE001 — 記錄錯誤時不能再丟出錯誤
            pass


def _excepthook(exc_type, exc, tb):
    record("未處理的例外", "".join(traceback.format_exception(exc_type, exc, tb)))
    sys.__excepthook__(exc_type, exc, tb)


def _thread_excepthook(args):
    if args.exc_type is SystemExit:
        return
    name = args.thread.name if args.thread else "?"
    record(f"執行緒例外（{name}）", "".join(traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)))


def adopt_leftovers(directory=None):
    """上次若是直接當掉，暫存資料夾會留下有內容的 fault 檔：搬進 crash_log/。空檔案直接刪除。
    Windows 上別的執行中程式正開著的檔案搬不動（也刪不掉），會自動略過。"""
    pattern = os.path.join(directory or tempfile.gettempdir(), _FAULT_PREFIX + "*.log")
    for path in glob.glob(pattern):
        if path == _state["fault_path"]:
            continue
        try:
            size = os.path.getsize(path)
            stamp = datetime.fromtimestamp(os.path.getmtime(path))
        except OSError:
            continue
        try:
            if size == 0:
                os.remove(path)
                continue
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                content = f.read()
            os.remove(path)  # 先刪（被佔用時會失敗而略過），成功才寫入，避免重複
        except OSError:
            continue
        record(f"程式曾直接當掉（{stamp:%Y-%m-%d %H:%M:%S}）", content)


def _cleanup():
    """正常結束：沒有內容就刪掉暫存檔；有內容（理論上很少見）就保留到下次啟動搬進 crash_log/。"""
    f, path = _state["fault_file"], _state["fault_path"]
    if f is None or path is None:
        return
    try:
        faulthandler.disable()
        f.flush()
        empty = os.path.getsize(path) == 0
        f.close()
        if empty:
            os.remove(path)
    except (OSError, ValueError):
        pass
    _state["fault_file"] = _state["fault_path"] = None


def enable(base=None):
    """啟用錯誤記錄。呼叫時不會建立 crash_log/。"""
    if base:
        set_base_dir(base)
    sys.excepthook = _excepthook
    threading.excepthook = _thread_excepthook
    adopt_leftovers()
    try:
        path = os.path.join(tempfile.gettempdir(), f"{_FAULT_PREFIX}{os.getpid()}.log")
        f = open(path, "w", encoding="utf-8")
        faulthandler.enable(file=f, all_threads=True)
        _state["fault_file"], _state["fault_path"] = f, path
        atexit.register(_cleanup)
    except (OSError, ValueError, AttributeError):
        pass


def attach_pywebview_logging():
    """讓 pywebview 內部回報的錯誤也進入 crash_log（只有真的出錯時才會寫入）。"""
    logger = logging.getLogger("pywebview")
    if not any(isinstance(h, _ErrorHandler) for h in logger.handlers):
        logger.addHandler(_ErrorHandler())
