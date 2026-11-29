import unittest

from modules import redeem, webui


class ParseCodesTest(unittest.TestCase):
    def test_strip_dedupe_keep_order(self):
        self.assertEqual(webui.parse_codes("  A1 \n\nB2\r\nA1\n C3"), ["A1", "B2", "C3"])

    def test_empty(self):
        self.assertEqual(webui.parse_codes(""), [])
        self.assertEqual(webui.parse_codes(None), [])


class IntervalTest(unittest.TestCase):
    def test_normal_and_adjusted(self):
        self.assertEqual(webui.normalize_interval("2.5"), (2.5, False))
        self.assertEqual(webui.normalize_interval(" 0.1 "), (redeem.MIN_INTERVAL, True))

    def test_invalid(self):
        for bad in ("", "abc", "nan", "inf", "-inf"):
            with self.assertRaises(ValueError, msg=bad):
                webui.normalize_interval(bad)


class ApiSurfaceTest(unittest.TestCase):
    def test_credentials_are_never_public(self):
        api = webui.Api(".")
        public = [n for n in dir(api) if not n.startswith("_")]
        self.assertFalse([n for n in public if "token" in n.lower() or "cred" in n.lower() and n != "load_credentials"])
        self.assertIsNone(api._credentials)


if __name__ == "__main__":
    unittest.main()
