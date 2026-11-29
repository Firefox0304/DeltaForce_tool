# modules/clipboard.py
"""讀取剪貼簿的文字（只有 Windows 有作用）。

為什麼在 Python 端讀：WebView 讀剪貼簿常被權限擋住。剪貼簿內容只在記憶體中使用，不寫進任何檔案。
"""
import sys
import time

_CF_UNICODETEXT = 13
_MAX_TEXT = 1_000_000  # 序號清單可能很長，上限放寬到約 100 萬字
_text_cache = {"seq": 0, "text": ""}


def _user32_kernel32():
    import ctypes
    from ctypes import wintypes
    u, k = ctypes.windll.user32, ctypes.windll.kernel32
    u.OpenClipboard.argtypes = [wintypes.HWND]
    u.OpenClipboard.restype = wintypes.BOOL
    u.CloseClipboard.restype = wintypes.BOOL
    u.GetClipboardData.argtypes = [wintypes.UINT]
    u.GetClipboardData.restype = wintypes.HANDLE
    u.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    u.IsClipboardFormatAvailable.restype = wintypes.BOOL
    u.GetClipboardSequenceNumber.restype = wintypes.DWORD
    k.GlobalLock.argtypes = [wintypes.HANDLE]
    k.GlobalLock.restype = ctypes.c_void_p
    k.GlobalUnlock.argtypes = [wintypes.HANDLE]
    k.GlobalUnlock.restype = wintypes.BOOL
    return u, k


def sequence_number():
    """剪貼簿每次變動都會加一；用它判斷「有沒有變」，沒變就不必真的去讀內容。非 Windows 回傳 0。"""
    if sys.platform != "win32":
        return 0
    try:
        return int(_user32_kernel32()[0].GetClipboardSequenceNumber())
    except Exception:  # noqa: BLE001
        return 0


def read_text():
    """讀剪貼簿的文字；沒有文字、被別的程式佔用、不是 Windows 都回傳 ""（不丟例外）。"""
    if sys.platform != "win32":
        return ""
    try:
        import ctypes
        u, k = _user32_kernel32()
        if not u.IsClipboardFormatAvailable(_CF_UNICODETEXT):
            return ""
        for _ in range(5):  # 剪貼簿可能剛好被別的程式開著，稍等一下再試
            if u.OpenClipboard(None):
                break
            time.sleep(0.02)
        else:
            return ""
        try:
            handle = u.GetClipboardData(_CF_UNICODETEXT)
            if not handle:
                return ""
            pointer = k.GlobalLock(handle)
            if not pointer:
                return ""
            try:
                return ctypes.wstring_at(pointer)[:_MAX_TEXT]
            finally:
                k.GlobalUnlock(handle)
        finally:
            u.CloseClipboard()
    except Exception:  # noqa: BLE001
        return ""


def read_text_cached():
    """和 read_text 一樣，但剪貼簿沒有變動時直接用上次的結果（網頁會頻繁詢問）。"""
    seq = sequence_number()
    if seq and seq == _text_cache["seq"]:
        return _text_cache["text"]
    text = read_text()
    if seq:
        _text_cache["seq"], _text_cache["text"] = seq, text
    return text


def has_text():
    """剪貼簿目前有沒有（非空白的）文字。"""
    return bool(read_text_cached().strip())
