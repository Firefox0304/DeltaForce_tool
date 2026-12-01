import hashlib
import json
import unittest
from urllib.parse import unquote

import requests

from modules import redeem


class FakeResponse:
    def __init__(self, status=200, payload=None, text=""):
        self.status_code, self._payload, self.text = status, payload, text

    def json(self):
        if self._payload is None:
            raise ValueError("no json")
        return self._payload


class FakeSession:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.calls = response, error, []

    def post(self, url, data=None, headers=None, timeout=None):
        self.calls.append((url, data))
        if self.error:
            raise self.error
        return self.response


class ParseCredentialsTest(unittest.TestCase):
    USER_INFO = '%7B%22openid%22%3A%22OID123%22%2C%22token%22%3A%22TOK456%22%7D'

    def test_netscape_cookies(self):
        line = f"redeem.df.garena.sg\tFALSE\t/\tTRUE\t0\tuser_info\t{self.USER_INFO}"
        self.assertEqual(redeem.parse_credentials("# Netscape HTTP Cookie File\n" + line), ("OID123", "TOK456", ""))

    def test_httponly_prefix(self):
        line = f"#HttpOnly_redeem.df.garena.sg\tFALSE\t/\tTRUE\t0\tuser_info\t{self.USER_INFO}"
        self.assertEqual(redeem.parse_credentials(line), ("OID123", "TOK456", ""))

    def test_user_info_assignment_and_bare_value(self):
        self.assertEqual(redeem.parse_credentials("a=1; user_info=" + self.USER_INFO + "; b=2"), ("OID123", "TOK456", ""))
        self.assertEqual(redeem.parse_credentials(self.USER_INFO), ("OID123", "TOK456", ""))

    def test_url_params_and_lines(self):
        self.assertEqual(redeem.parse_credentials("https://x/?openid=AAA&token=BBB&z=1"), ("AAA", "BBB", ""))
        self.assertEqual(redeem.parse_credentials("openid=AAA\ntoken=BBB"), ("AAA", "BBB", ""))

    def test_user_name(self):
        # 範本：user_name 的值是 URL 編碼的中文
        value = "{%22openid%22:%22OID%22,%22token%22:%22TOK%22,%22user_name%22:%22%E6%B8%AC%E8%A9%A6%22}"
        line = f"redeem.df.garena.sg\tFALSE\t/\tFALSE\t0\tuser_info\t{value}"
        self.assertEqual(redeem.parse_credentials("# Netscape HTTP Cookie File\n" + line), ("OID", "TOK", "測試"))
        self.assertEqual(redeem.parse_credentials("user_info=" + value), ("OID", "TOK", "測試"))
        self.assertEqual(redeem.parse_credentials(value), ("OID", "TOK", "測試"))

    def test_user_name_missing_or_empty(self):
        for extra in ("", ",%22user_name%22:%22%22", ",%22user_name%22:null"):
            value = "{%22openid%22:%22OID%22,%22token%22:%22TOK%22" + extra + "}"
            self.assertEqual(redeem.parse_credentials("user_info=" + value), ("OID", "TOK", ""))

    def test_garbage(self):
        self.assertIsNone(redeem.parse_credentials("nothing useful here"))
        self.assertIsNone(redeem.parse_credentials("openid=only"))


class SigningTest(unittest.TestCase):
    def test_signature_matches_algorithm(self):
        url = redeem.build_signed_url("AB CD", "OID", "TOK", u="uuid-1", ts="1700000000")
        base, s = url.rsplit("&s=", 1)
        path_query = base.split(redeem.API_HOST, 1)[1]
        expected = hashlib.md5((unquote(path_query) + "&appkey=" + redeem.APP_KEY).encode("utf-8")).hexdigest()
        self.assertEqual(s, expected)
        self.assertIn("cdkey=AB%20CD", url)
        self.assertTrue(url.startswith("https://" + redeem.API_HOST + redeem.API_PATH))


class ClassifyTest(unittest.TestCase):
    def test_success_variants(self):
        self.assertEqual(redeem.classify({"code": 0, "data": {"result": 0, "errmsg": "ok"}})[:2], ("ok", "兌換成功"))
        self.assertEqual(redeem.classify({"code": 0, "data": {"result": 5, "errmsg": "x"}})[0], "ok")
        self.assertEqual(redeem.classify({"code": 0, "msg": "m", "data": None})[0], "ok")

    def test_table_and_unknown(self):
        self.assertEqual(redeem.classify({"code": 400067})[:2], ("warn", "已達兌換上限"))
        self.assertEqual(redeem.classify({"code": 400054})[:2], ("bad", "序號不符（無效）"))
        kind, label, code, _ = redeem.classify({"code": 999, "msg": "?"})
        self.assertEqual((kind, code), ("unknown", 999))
        self.assertIn("999", label)


class RedeemOnceTest(unittest.TestCase):
    def test_success(self):
        session = FakeSession(FakeResponse(200, {"code": 0, "data": {"result": 0, "errmsg": ""}}))
        kind, label, code, _ = redeem.redeem_once(session, "CDKEY", "OID", "TOK")
        self.assertEqual((kind, label, code), ("ok", "兌換成功", 0))
        url, body = session.calls[0]
        self.assertEqual(json.loads(body)["cdkey"], "CDKEY")

    def test_network_error_hides_credentials(self):
        session = FakeSession(error=requests.ConnectionError("failed for OID with TOK"))
        kind, label, _, msg = redeem.redeem_once(session, "C", "OID", "TOK")
        self.assertEqual((kind, label), ("error", "網路錯誤"))
        self.assertNotIn("OID", msg)
        self.assertNotIn("TOK", msg)

    def test_auth_failures(self):
        self.assertEqual(redeem.redeem_once(FakeSession(FakeResponse(403)), "C", "O", "T")[0], "auth")
        self.assertEqual(redeem.redeem_once(FakeSession(FakeResponse(200, {"code": 300001})), "C", "O", "T")[0], "auth")

    def test_non_json(self):
        kind, label, _, _ = redeem.redeem_once(FakeSession(FakeResponse(502, None, "<html>bad</html>")), "C", "O", "T")
        self.assertEqual(kind, "unknown")
        self.assertIn("502", label)


if __name__ == "__main__":
    unittest.main()
