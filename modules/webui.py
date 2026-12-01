# modules/webui.py
"""網頁介面（web/）與 Python 之間的橋接。

介面是 web/ 內的 HTML；兌換邏輯在 modules/redeem.py。憑證（openid、token）只存在這個檔案的記憶體裡，
絕不傳給網頁——網頁只會拿到 openid 用來顯示。
"""
import csv
import json
import math
import os
import threading
from datetime import datetime

import requests

from modules import clipboard, crashlog, redeem
from modules.version import APP_NAME, APP_VERSION
from modules.winshell import WindowMixin

LOG = crashlog.get()
CLOSE_WAIT_SECONDS = 20  # 關閉視窗時，最多等待兌換執行緒收尾的秒數
SUCCESS_LABEL = "兌換成功"
BG_COLOR = "#0b0f17"     # 視窗背景色，與 web/style.css 的 --bg 相同（避免開啟時閃白）
FILE_TXT = ("文字檔 (*.txt)", "所有檔案 (*.*)")
NETSCAPE_MARK = "# netscape http cookie file"  # 拖放時，第一行有這串就當成憑證檔（不分大小寫）


def _dialog_type(webview, name):
    """pywebview 6 以後用 webview.FileDialog.XXX，舊版用 webview.XXX_DIALOG。"""
    file_dialog = getattr(webview, "FileDialog", None)
    return getattr(file_dialog, name) if file_dialog else getattr(webview, f"{name}_DIALOG")


def parse_codes(text):
    """序號文字 → 清單：每行一組，去除空白與重複，保留第一次出現的順序。"""
    seen, codes = set(), []
    for line in str(text or "").splitlines():
        code = line.strip()
        if code and code not in seen:
            seen.add(code)
            codes.append(code)
    return codes


def normalize_interval(raw):
    """兌換間隔文字 → (秒數, 是否被調整)。不是有限的數字會丟 ValueError；低於下限就拉到下限。"""
    value = float(str(raw).strip())
    if not math.isfinite(value):
        raise ValueError("interval must be finite")
    if value < redeem.MIN_INTERVAL:
        return redeem.MIN_INTERVAL, True
    return value, False


def classify_dropped_file(path):
    """拖進來的 .txt 是什麼：第一行含「# Netscape HTTP Cookie File」是憑證（"cookie"），其餘當序號（"codes"）。
    只讀開頭一小段，不會因為很大的檔案而卡住；讀不了會丟 OSError。"""
    with open(path, "r", encoding="utf-8-sig", errors="replace") as f:
        head = f.read(512)
    first_line = head.splitlines()[0] if head.strip() else ""
    return "cookie" if NETSCAPE_MARK in first_line.lower() else "codes"


class Api(WindowMixin):
    # 注意：pywebview 會把公開屬性都曝露給網頁，所以內部狀態一律用底線開頭，只留要給網頁呼叫的方法公開。
    def __init__(self, base_dir):
        self._base_dir = base_dir
        self._window = None
        self._credentials = None   # (openid, token, user_name)，只存記憶體
        self._verified = False
        self._verifying = False
        self._records = []         # 結果記錄（不含憑證）
        self._stop = threading.Event()
        self._worker = None
        self._running = False
        self._file_drop_ok = False  # 這個 pywebview 版本能不能取得拖進來的檔案路徑
        self._init_window_state()  # 視窗控制用的內部狀態（見 modules/winshell.py）

    # ----------------------------------------------------------- Python → 網頁
    def _emit(self, **event):
        if self._window is None:
            return
        try:
            self._window.evaluate_js(f"window.__py && window.__py({json.dumps(event)})")
        except Exception as exc:  # noqa: BLE001 — 視窗關閉中時送事件會失敗，忽略即可
            LOG.debug("emit failed: %s", exc)

    # ----------------------------------------------------------- 基本資訊
    def get_info(self):
        return {"name": APP_NAME, "version": APP_VERSION, "file_drop": self._file_drop_ok,
                "interval": redeem.DEFAULT_INTERVAL, "min_interval": redeem.MIN_INTERVAL}

    def report_error(self, text):
        """網頁（JavaScript）出錯時回報；這時才會建立 crash_log/。"""
        crashlog.record_js_error(text)
        return True

    # ----------------------------------------------------------- 剪貼簿
    def clip_has_text(self):
        return clipboard.has_text()

    def clip_text(self):
        return clipboard.read_text().replace("\r\n", "\n").strip()

    # ----------------------------------------------------------- 憑證
    def load_credentials(self):
        """選檔、解析，成功就在背景驗證；驗證結果以 verify 事件通知網頁。"""
        if self._running or self._verifying:
            return {"ok": False, "error": "busy"}
        import webview
        result = self._window.create_file_dialog(_dialog_type(webview, "OPEN"), file_types=FILE_TXT)
        if not result:
            return {"ok": False, "cancelled": True}
        return self._load_credentials_from(result[0])

    def _load_credentials_from(self, path):
        """讀取並解析憑證檔（按鈕選檔與拖放共用），成功就開始背景驗證。"""
        try:
            with open(path, "r", encoding="utf-8-sig") as f:
                creds = redeem.parse_credentials(f.read())
        except (OSError, UnicodeDecodeError) as exc:
            return {"ok": False, "error": "read", "detail": type(exc).__name__}
        self._credentials = None
        self._verified = False
        if not creds:
            return {"ok": False, "error": "parse"}
        self._verifying = True
        threading.Thread(target=self._verify, args=(creds,), daemon=True).start()
        return {"ok": True, "checking": True}

    def _verify(self, creds):
        """背景執行緒：用 VERIFY_CDKEY 送一次請求，確認憑證與簽章可用。"""
        openid, token, user_name = creds
        session = requests.Session()
        try:
            kind, label, rcode, msg = redeem.redeem_once(session, redeem.VERIFY_CDKEY, openid, token)
        except Exception:  # noqa: BLE001
            crashlog.record_exception("憑證驗證錯誤")
            kind, label, rcode, msg = "error", "驗證時發生內部錯誤", "", ""
        finally:
            session.close()
        ok = kind in ("ok", "warn", "bad") and rcode in redeem.VERIFY_OK_CODES
        self._credentials, self._verified = (creds, True) if ok else (None, False)
        self._verifying = False
        reason = "" if ok else label + (f"，{msg}" if msg else "")
        self._emit(type="verify", ok=ok, openid=openid if ok else "", user_name=user_name if ok else "", reason=reason)

    # ----------------------------------------------------------- 序號
    def import_codes(self):
        if self._running:
            return {"ok": False, "error": "busy"}
        import webview
        result = self._window.create_file_dialog(_dialog_type(webview, "OPEN"), file_types=FILE_TXT)
        if not result:
            return {"ok": False, "cancelled": True}
        try:
            with open(result[0], "r", encoding="utf-8-sig") as f:
                return {"ok": True, "text": f.read()}
        except (OSError, UnicodeDecodeError) as exc:
            return {"ok": False, "error": "read", "detail": type(exc).__name__}

    # ----------------------------------------------------------- 拖放 .txt
    def _on_dom_drop(self, event):
        """pywebview 的 drop 事件：取出拖進來的檔案路徑，由 Python 讀檔（憑證不經過網頁），再通知網頁。"""
        try:
            files = (event.get("dataTransfer") or {}).get("files") or []
            paths = [f.get("pywebviewFullPath") for f in files if isinstance(f, dict) and f.get("pywebviewFullPath")]
            if paths:
                self._emit(type="dropped", **self._handle_dropped(paths))
        except Exception:  # noqa: BLE001 — 拖放失敗不該影響其他功能
            crashlog.record_exception("拖放處理錯誤")

    def _handle_dropped(self, paths):
        """依檔案內容分流：Netscape 憑證檔 → 載入憑證（只取第一個）；其他 .txt → 序號；不是 .txt → 略過。"""
        if self._running or self._verifying:
            return {"busy": True}
        codes_texts, cookie_path, ignored, bad, failed = [], None, 0, [], []
        for path in paths:
            name = os.path.basename(path)
            if not name.lower().endswith(".txt"):
                bad.append(name)
                continue
            try:
                kind = classify_dropped_file(path)
                if kind == "cookie":
                    if cookie_path is None:
                        cookie_path = path
                    else:
                        ignored += 1
                else:
                    with open(path, "r", encoding="utf-8-sig") as f:
                        codes_texts.append(f.read().strip())
            except (OSError, UnicodeDecodeError):
                failed.append(name)
        return {"busy": False, "bad": bad, "failed": failed, "ignored": ignored,
                "codes_files": len(codes_texts),
                "codes": "\n".join(t for t in codes_texts if t),
                "cookie": self._load_credentials_from(cookie_path) if cookie_path else None}

    # ----------------------------------------------------------- 執行控制
    def start(self, codes_text, interval_raw):
        if self._running:
            return {"ok": False, "error": "busy"}
        if self._verifying or not self._credentials or not self._verified:
            return {"ok": False, "error": "no_creds"}
        codes = parse_codes(codes_text)
        if not codes:
            return {"ok": False, "error": "no_codes"}
        try:
            interval, adjusted = normalize_interval(interval_raw)
        except ValueError:
            return {"ok": False, "error": "bad_interval"}
        self._records = []
        self._stop.clear()
        self._running = True
        self._worker = threading.Thread(target=self._run, args=(codes, interval, self._credentials), daemon=True)
        self._worker.start()
        return {"ok": True, "total": len(codes), "interval": interval, "adjusted": adjusted}

    def stop(self):
        self._stop.set()
        return True

    def _run(self, codes, interval, creds):
        """背景執行緒：依序兌換，每一筆結果即時通知網頁。"""
        openid, token, _ = creds
        session = requests.Session()
        total = len(codes)
        error_streak = 0
        stop_reason = None
        self._emit(type="start", total=total)  # 先通知網頁清空上一輪結果；事件依序送達，不會和第一筆結果搶順序
        try:
            for i, code in enumerate(codes, 1):
                if self._stop.is_set():
                    stop_reason = "已手動停止"
                    break
                kind, label, rcode, msg = redeem.redeem_once(session, code, openid, token)
                now = datetime.now().strftime("%H:%M:%S")
                self._records.append({"time": now, "cdkey": code, "result": label, "code": rcode, "message": msg})
                self._emit(type="row", i=i, total=total, time=now, code=code, kind=kind,
                           label=label, rcode=rcode, msg=msg)

                if kind == "auth":
                    stop_reason = "憑證可能已失效，請重新匯入後再試"
                    break
                error_streak = error_streak + 1 if kind == "error" else 0
                if error_streak >= redeem.ERROR_STREAK_LIMIT:
                    stop_reason = f"連續 {redeem.ERROR_STREAK_LIMIT} 次網路錯誤，已停止"
                    break
                if i < total and self._stop.wait(interval):
                    stop_reason = "已手動停止"
                    break
        except Exception:  # noqa: BLE001
            crashlog.record_exception("兌換執行緒錯誤")
            stop_reason = "發生內部錯誤，已停止（詳見 crash_log 資料夾）"
        finally:
            session.close()
        done = len(self._records)
        ok = sum(1 for r in self._records if r["result"] == SUCCESS_LABEL)
        self._running = False
        self._emit(type="done", processed=done, ok=ok, reason=stop_reason or "")
        self._flash_taskbar()

    # ----------------------------------------------------------- 匯出
    def export_records(self):
        records = list(self._records)
        if not records:
            return {"ok": False, "error": "empty"}
        import webview
        result = self._window.create_file_dialog(
            _dialog_type(webview, "SAVE"), save_filename=f"redeem_{datetime.now():%Y%m%d_%H%M%S}.csv",
            file_types=("CSV (*.csv)",))
        if not result:
            return {"ok": False, "cancelled": True}
        path = str(result[0] if isinstance(result, (list, tuple)) else result)
        if not path.lower().endswith(".csv"):
            path += ".csv"
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.DictWriter(f, fieldnames=["time", "cdkey", "result", "code", "message"])
                writer.writeheader()
                writer.writerows(records)
        except OSError as exc:
            return {"ok": False, "error": "write", "detail": type(exc).__name__}
        return {"ok": True}

    # ----------------------------------------------------------- 關閉視窗
    def request_close(self):
        """網頁按下關閉鈕時先問：兌換進行中就要先讓使用者確認。"""
        return {"running": self._running}

    def stop_and_close(self):
        """使用者確認「停止並結束」：停止兌換、等執行緒收尾（最多 CLOSE_WAIT_SECONDS 秒），再通知網頁播關閉動畫。"""
        self._stop.set()
        threading.Thread(target=self._wait_then_close, daemon=True).start()
        return True

    def _wait_then_close(self):
        worker = self._worker
        if worker is not None and worker.is_alive():
            worker.join(CLOSE_WAIT_SECONDS)
        self._emit(type="do_close")

    def _before_close(self):
        self._stop.set()

    def on_closing(self):
        self._stop.set()


def main(resource_dir):
    """resource_dir：web/ 所在的資料夾。單檔 exe 時是 PyInstaller 的暫存解壓資料夾，不是 exe 旁邊。"""
    import webview

    crashlog.attach_pywebview_logging()
    api = Api(resource_dir)
    window = webview.create_window(
        APP_NAME, os.path.join(resource_dir, "web", "index.html"),
        js_api=api, width=1060, height=740, min_size=(880, 620),
        frameless=True, easy_drag=False, resizable=True,  # 標題列由網頁自己畫；拖曳移動由 win_start_drag 處理
        background_color=BG_COLOR)
    api._window = window
    window.events.closing += api.on_closing
    try:  # 拖放檔案需要 pywebview 的 DOM 事件；沒有的舊版就不啟用（按鈕匯入不受影響）
        from webview.dom import DOMEventHandler
        api._file_drop_ok = True
    except Exception:  # noqa: BLE001
        LOG.warning("This pywebview has no DOM events; dropping files is disabled")
    loaded = getattr(window.events, "loaded", None)
    if api._file_drop_ok and loaded is not None:
        def register_drop(*_):
            try:
                window.dom.document.events.drop += DOMEventHandler(lambda e: api._on_dom_drop(e), True, True)
            except Exception as exc:  # noqa: BLE001
                LOG.warning("Failed registering drop handler: %s", exc)
        loaded += register_drop
    for name in ("shown", "moved"):  # 視窗顯示與移到別的螢幕（或工作列位置變了）時，更新最大化範圍
        event = getattr(window.events, name, None)
        if event is not None:
            event += (lambda *_: api._apply_work_area_throttled())
    shown = getattr(window.events, "shown", None)
    if shown is not None:  # 視窗建立後補上最小化框，Win+M 才會處理這個無邊框視窗
        shown += (lambda *_: (api._enable_minimize_box(), api._install_minimize_hook(), api._start_minimize_watcher()))
    for name, value in (("maximized", True), ("restored", False)):
        event = getattr(window.events, name, None)
        if event is not None:
            event += (lambda *_, v=value: api._set_maximized(v))
    webview.start()
    api._stop.set()
