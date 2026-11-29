import faulthandler
import os
import sys
import tempfile
import threading
import unittest

from modules import crashlog


class CrashLogTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = self.tmp.name
        crashlog.set_base_dir(self.base)
        crashlog._state["js_reports"] = 0
        self.crash = os.path.join(self.base, "crash_log")

    def tearDown(self):
        self.tmp.cleanup()

    def test_folder_is_not_created_until_an_error(self):
        self.assertFalse(os.path.exists(self.crash))
        crashlog.get().warning("普通訊息不會建立資料夾")
        self.assertFalse(os.path.exists(self.crash))
        path = crashlog.record("測試錯誤", "內容")
        self.assertTrue(os.path.isdir(self.crash))
        with open(path, encoding="utf-8") as f:
            text = f.read()
        self.assertIn("測試錯誤", text)
        self.assertIn("內容", text)

    def test_old_folder_name_is_not_used(self):
        crashlog.record("x", "y")
        self.assertFalse(os.path.exists(os.path.join(self.base, "logs")))

    def test_record_exception_has_traceback(self):
        try:
            raise ValueError("boom")
        except ValueError as exc:
            path = crashlog.record_exception("例外", exc)
        with open(path, encoding="utf-8") as f:
            self.assertIn("ValueError: boom", f.read())

    def test_prune(self):
        os.makedirs(self.crash)
        for i in range(crashlog.MAX_FILES + 5):
            with open(os.path.join(self.crash, f"old_{i:02d}.log"), "w") as f:
                f.write("x")
            os.utime(os.path.join(self.crash, f"old_{i:02d}.log"), (1000 + i, 1000 + i))
        crashlog.record("新的", "z")
        self.assertLessEqual(len(os.listdir(self.crash)), crashlog.MAX_FILES)

    def test_js_error_cap(self):
        for _ in range(crashlog.MAX_JS_REPORTS):
            self.assertIsNotNone(crashlog.record_js_error("e"))
        self.assertIsNone(crashlog.record_js_error("e"))

    def test_adopt_leftovers(self):
        temp = os.path.join(self.base, "tmp")
        os.makedirs(temp)
        empty = os.path.join(temp, "df_redeem_fault_1.log")
        full = os.path.join(temp, "df_redeem_fault_2.log")
        open(empty, "w").close()
        with open(full, "w", encoding="utf-8") as f:
            f.write("Fatal Python error: Segmentation fault")
        crashlog.adopt_leftovers(temp)
        self.assertFalse(os.path.exists(empty))
        self.assertFalse(os.path.exists(full))
        files = os.listdir(self.crash)
        self.assertEqual(len(files), 1)
        with open(os.path.join(self.crash, files[0]), encoding="utf-8") as f:
            self.assertIn("Segmentation fault", f.read())

    def test_adopt_nothing_creates_nothing(self):
        temp = os.path.join(self.base, "tmp2")
        os.makedirs(temp)
        open(os.path.join(temp, "df_redeem_fault_9.log"), "w").close()
        crashlog.adopt_leftovers(temp)
        self.assertFalse(os.path.exists(self.crash))

    def test_enable_and_clean_exit_leave_no_folder(self):
        old_hook, old_thread_hook = sys.excepthook, threading.excepthook
        try:
            crashlog.enable(self.base)
            fault = crashlog._state["fault_path"]
            self.assertTrue(fault and os.path.exists(fault))
            crashlog._cleanup()
            self.assertFalse(os.path.exists(fault))
            self.assertFalse(os.path.exists(self.crash))
        finally:
            faulthandler.disable()
            sys.excepthook, threading.excepthook = old_hook, old_thread_hook


if __name__ == "__main__":
    unittest.main()
