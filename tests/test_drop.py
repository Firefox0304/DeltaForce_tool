import os
import tempfile
import unittest

from modules import webui

COOKIE = ("# Netscape HTTP Cookie File\n# https://curl.haxx.se/rfc/cookie_spec.html\n"
          "redeem.df.garena.sg\tFALSE\t/\tTRUE\t0\tuser_info\t%7B%22openid%22%3A%22O1%22%2C%22token%22%3A%22T1%22%7D\n")


class DropTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.api = webui.Api(self.tmp.name)
        self.verified = []
        self.api._verify = lambda creds: self.verified.append(creds)  # 不真的連網路驗證

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, text, encoding="utf-8"):
        path = os.path.join(self.tmp.name, name)
        with open(path, "w", encoding=encoding, newline="") as f:
            f.write(text)
        return path

    def test_classify(self):
        self.assertEqual(webui.classify_dropped_file(self.write("a.txt", COOKIE)), "cookie")
        self.assertEqual(webui.classify_dropped_file(self.write("b.txt", "# netscape http cookie file\nx")), "cookie")
        self.assertEqual(webui.classify_dropped_file(self.write("c.txt", "\ufeff# Netscape HTTP Cookie File\r\nx", "utf-8")), "cookie")
        self.assertEqual(webui.classify_dropped_file(self.write("d.txt", "AAAA\n# Netscape HTTP Cookie File\n")), "codes")
        self.assertEqual(webui.classify_dropped_file(self.write("e.txt", "")), "codes")
        self.assertEqual(webui.classify_dropped_file(self.write("f.txt", "AAAA-1111\nBBBB-2222\n")), "codes")

    def test_codes_only(self):
        r = self.api._handle_dropped([self.write("1.txt", "A1\nB2\n"), self.write("2.txt", "C3\n")])
        self.assertFalse(r["busy"])
        self.assertEqual((r["codes"], r["codes_files"], r["cookie"]), ("A1\nB2\nC3", 2, None))

    def test_cookie_loads_credentials_and_verifies(self):
        r = self.api._handle_dropped([self.write("cookies.txt", COOKIE)])
        self.assertEqual(r["cookie"], {"ok": True, "checking": True})
        self.assertEqual(r["codes_files"], 0)
        self.assertEqual(self.verified, [("O1", "T1", "")])
        self.assertTrue(self.api._verifying)

    def test_mixed_drop(self):
        paths = [self.write("pic.png", "x"), self.write("codes.txt", "A1"), self.write("c1.txt", COOKIE),
                 self.write("c2.txt", COOKIE), os.path.join(self.tmp.name, "missing.txt")]
        r = self.api._handle_dropped(paths)
        self.assertEqual(r["bad"], ["pic.png"])
        self.assertEqual(r["failed"], ["missing.txt"])
        self.assertEqual((r["ignored"], r["codes"]), (1, "A1"))
        self.assertTrue(r["cookie"]["ok"])
        self.assertEqual(len(self.verified), 1)

    def test_bad_cookie_content(self):
        r = self.api._handle_dropped([self.write("c.txt", "# Netscape HTTP Cookie File\nnothing\n")])
        self.assertEqual(r["cookie"], {"ok": False, "error": "parse"})
        self.assertEqual(self.verified, [])

    def test_busy(self):
        self.api._running = True
        self.assertEqual(self.api._handle_dropped([self.write("a.txt", "A")]), {"busy": True})
        self.api._running, self.api._verifying = False, True
        self.assertEqual(self.api._handle_dropped([self.write("a.txt", "A")]), {"busy": True})

    def test_on_dom_drop_emits_event(self):
        events = []
        self.api._emit = lambda **e: events.append(e)
        path = self.write("a.txt", "A1\n")
        self.api._on_dom_drop({"dataTransfer": {"files": [{"pywebviewFullPath": path}, {"name": "no-path"}]}})
        self.assertEqual(events[0]["type"], "dropped")
        self.assertEqual(events[0]["codes"], "A1")
        self.api._on_dom_drop({"dataTransfer": {"files": []}})
        self.assertEqual(len(events), 1)


if __name__ == "__main__":
    unittest.main()
