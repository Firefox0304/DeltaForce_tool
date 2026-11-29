"""三角洲行動 批量序號兌換工具 啟動器（網頁介面版，僅支援 Windows）。

介面是 web/ 內的 HTML；兌換邏輯在 modules/。這個檔案只負責：
找到程式資料夾、啟用錯誤記錄（crash_log，只有出錯時才會建立）、pywebview 或 requests 缺失時自動 pip 安裝
（打包成 exe 後不做），然後啟動 modules.webui。
"""
import importlib
import importlib.util
import os
import subprocess
import sys
import traceback

BASE_DIR = os.path.dirname(sys.executable) if getattr(sys, "frozen", False) \
    else os.path.dirname(os.path.abspath(__file__))
if BASE_DIR not in sys.path:
    sys.path.insert(0, BASE_DIR)

TITLE = "三角洲行動 批量序號兌換工具"
# (模組名稱, pip 套件名稱)；固定寫死，不接受外部輸入
REQUIRED_PACKAGES = (("webview", "pywebview"), ("requests", "requests"))


def show_error(text):
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(0, text, TITLE, 0x10)
    except Exception:  # noqa: BLE001
        if sys.stderr:
            sys.stderr.write(text + "\n")


def missing_packages():
    """回傳缺少的 pip 套件名稱（只檢查是否存在，不實際載入）。"""
    missing = []
    for module, pip_name in REQUIRED_PACKAGES:
        try:
            found = importlib.util.find_spec(module) is not None
        except (ImportError, ValueError):
            found = False
        if not found:
            missing.append(pip_name)
    return missing


def ensure_packages():
    """缺少套件時自動 pip 安裝（沒有進度視窗，請稍候）。成功或不缺回傳 True。"""
    # 這兩行讓 PyInstaller 打包時一定會把套件收進 exe（modules/ 是外部檔案，它看不到裡面的匯入）
    try:
        import requests  # noqa: F401
        import webview  # noqa: F401
        return True
    except ImportError:
        pass
    if getattr(sys, "frozen", False):  # exe 內建這些套件；缺少代表打包有問題，不做自動安裝
        return False
    missing = missing_packages()
    if not missing:
        return False
    python = sys.executable
    if python.lower().endswith("pythonw.exe"):  # 安裝過程不需要視窗，但 pip 要用一般的 python.exe
        console = python[:-len("pythonw.exe")] + "python.exe"
        python = console if os.path.isfile(console) else python
    try:
        subprocess.run([python, "-m", "pip", "install", *missing], timeout=600,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=True)
        importlib.invalidate_caches()
        import requests  # noqa: F401,F811
        import webview  # noqa: F401,F811
        return True
    except Exception:  # noqa: BLE001
        return False


def report_startup_error(exc):
    """把啟動錯誤寫進 crash_log（這時才會建立資料夾）並跳出提示。"""
    saved = None
    try:
        from modules import crashlog
        crashlog.set_base_dir(BASE_DIR)
        saved = crashlog.record("啟動錯誤", traceback.format_exc())
    except Exception:  # noqa: BLE001
        pass
    detail = "\n\n詳細資訊已寫入 crash_log 資料夾。" if saved else "\n\n" + traceback.format_exc()[-1200:]
    show_error(f"程式啟動失敗：{exc}{detail}")


if __name__ == "__main__":
    try:
        from modules import crashlog
        crashlog.enable(BASE_DIR)  # 只啟用記錄，不會建立 crash_log
        if not ensure_packages():
            show_error("找不到 pywebview 或 requests，自動安裝也失敗。\n請在命令提示字元執行：\n  pip install -r requirements.txt")
            sys.exit(1)
        from modules import webui
        webui.main(BASE_DIR)
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        report_startup_error(exc)
        sys.exit(1)
