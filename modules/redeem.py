# modules/redeem.py
"""三角洲行動序號兌換的核心邏輯（與介面無關）：憑證解析、簽章、送出兌換、結果分類。

這個檔案的邏輯與 1.x 版單檔腳本完全相同，只是搬出來獨立成模組。

憑證 .txt 格式（擇一即可，程式自動解析）：
    1. 瀏覽器擴充套件（如 Get cookies.txt）匯出的 Netscape cookies.txt，
       內含 redeem.df.garena.sg 的 user_info Cookie
    2. 直接貼 user_info Cookie 的值，或 user_info=<值>
    3. 整串網址參數：...?openid=XXXX&token=YYYY&...
    4. 每行一個：
         openid=XXXX
         token=YYYY
憑證只存在記憶體，不會寫入任何檔案，匯出記錄也不含憑證。
"""
import hashlib
import json
import re
import time
import uuid
from urllib.parse import quote, unquote

import requests

API_HOST = "sg-act.playerinfinite.com"
API_PATH = "/api/proxy/present/CdkV2/RedeemCDKey"
APP_KEY = "intel#!2022$act"
GAME_ID = "30150"
CHANNEL = "10"
ACCOUNT_TYPE = "1"
LANG_TYPE = "zh-HK"
APP_A = "10005"

DEFAULT_INTERVAL = 2.0     # 預設兌換間隔（秒）
MIN_INTERVAL = 0.5         # 間隔下限（秒）
ERROR_STREAK_LIMIT = 3     # 連續幾次網路錯誤就自動停止
REQUEST_TIMEOUT = 15

# 憑證驗證：載入憑證後用這組序號送一次請求。
# 伺服器若回覆下列代碼，代表簽章與 token 都被接受（序號本身有沒有效不重要）。
VERIFY_CDKEY = "ABC123"
VERIFY_OK_CODES = {0, 400054, 400067, 400068}

HEADERS = {
    "accept": "application/json, text/plain, */*",
    "accept-language": "zh-TW,zh;q=0.9,zh-CN;q=0.8,en-US;q=0.7,en;q=0.6",
    "content-type": "application/json",
    "origin": "https://redeem.df.garena.sg",
    "referer": "https://redeem.df.garena.sg/",
    "sec-ch-ua": '"Not-A.Brand";v="99", "Google Chrome";v="157", "Chromium";v="157"',
    "sec-ch-ua-mobile": "?0",
    "sec-ch-ua-platform": '"Windows"',
    "sec-fetch-dest": "empty",
    "sec-fetch-mode": "cors",
    "sec-fetch-site": "cross-site",
    "user-agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/157.0.0.0 Safari/537.36"
    ),
}

# 代碼對照表：code -> (顯示文字, 類型)。之後遇到新代碼在這裡補即可。
# 類型：warn = 黃色、bad = 紅色
CODE_TABLE = {
    400067: ("已達兌換上限", "warn"),
    400068: ("已達兌換上限", "warn"),
    400054: ("序號不符（無效）", "bad"),
}

# 回應代碼若在此集合，代表 token 失效（頁面遇到會重新登入），視為憑證失效
AUTH_CODES = {300001}


# ───────────────────────── 核心邏輯 ─────────────────────────
def _creds_from_user_info(value):
    """user_info Cookie 的值（URL 編碼的 JSON）→ (openid, token, user_name)。
    與頁面一致，只讀 JSON 最外層的 openid、token 與 user_name；沒有 user_name 時為空字串。"""
    value = value.strip().strip('"')
    for _ in range(2):  # 通常解碼一次即可，保險多試一次
        try:
            data = json.loads(value)
        except ValueError:
            value = unquote(value)
            continue
        if isinstance(data, dict):
            openid, token = data.get("openid"), data.get("token")
            if openid and token:
                name = data.get("user_name")
                return str(openid), str(token), str(name).strip() if name else ""
        return None
    return None


def parse_credentials(text):
    """解析憑證，成功回傳 (openid, token, user_name)，失敗回傳 None。
    user_name 只有 cookies.txt／user_info 這兩類格式讀得到，其他格式為空字串。支援格式見檔案開頭說明。"""
    # 1. Netscape cookies.txt：以 Tab 分隔 7 欄，第 6 欄是名稱、第 7 欄是值
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("#HttpOnly_"):
            line = line[len("#HttpOnly_"):]
        elif line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) >= 7 and parts[5].strip() == "user_info":
            creds = _creds_from_user_info(parts[6])
            if creds:
                return creds

    # 2. user_info=<值>（單行或 Cookie 標頭格式）
    m = re.search(r'(?<![A-Za-z0-9_])user_info\s*=\s*([^;\s]+)', text)
    if m:
        creds = _creds_from_user_info(m.group(1))
        if creds:
            return creds

    # 3. 只貼了 user_info 的值本身
    stripped = text.strip()
    if stripped.startswith(("%7B", "%7b", "{")):
        creds = _creds_from_user_info(stripped.splitlines()[0])
        if creds:
            return creds

    # 4. 退回：openid=...&token=... 文字格式（順便忽略 Windows cURL 的 ^ 符號）
    cleaned = text.replace("^", "")

    def find(name):
        m = re.search(
            r'(?i)(?<![A-Za-z0-9_])' + name + r'["\']?\s*[=:]\s*["\']?([^&\s"\',;]+)',
            cleaned,
        )
        return m.group(1) if m else None

    openid, token = find("openid"), find("token")
    if openid and token:
        return openid, token, ""
    return None


def build_signed_url(cdkey, openid, token, u=None, ts=None):
    """依前端算法組出帶簽章的網址：s = MD5(路徑與參數 + &appkey=金鑰)。"""
    u = u or str(uuid.uuid4())
    ts = ts or str(int(round(time.time())))
    params = [
        ("cdkey", quote(cdkey, safe="")),
        ("channel", CHANNEL),
        ("game_id", GAME_ID),
        ("gameid", GAME_ID),
        ("openid", openid),
        ("token", token),
        ("account_type", ACCOUNT_TYPE),
        ("lang_type", LANG_TYPE),
        ("u", u),
        ("a", APP_A),
        ("ts", ts),
    ]
    path_query = API_PATH + "?" + "&".join(f"{k}={v}" for k, v in params)
    sign_source = unquote(path_query) + "&appkey=" + APP_KEY  # 對應前端 decodeURI
    s = hashlib.md5(sign_source.encode("utf-8")).hexdigest()
    return f"https://{API_HOST}{path_query}&s={s}"


def sanitize(text, openid, token):
    """避免憑證出現在錯誤訊息或記錄中。"""
    for secret in (openid, token):
        if secret:
            text = text.replace(secret, "***")
    return text


def classify(resp_json):
    """依回應 JSON 判斷結果，回傳 (kind, label, code, msg)。"""
    code = resp_json.get("code")
    msg = str(resp_json.get("msg", ""))
    data = resp_json.get("data")

    # code=0 一律算兌換成功，不論 data 的內容
    if code == 0:
        if isinstance(data, dict) and "result" in data:
            result = data.get("result")
            errmsg = str(data.get("errmsg", msg))
            if result == 0:
                return "ok", "兌換成功", code, errmsg
            # result 非 0 也算成功，但在訊息欄留下 result，方便日後確認實際代表的狀況
            return "ok", "兌換成功", code, f"result={result}：{errmsg}" if errmsg else f"result={result}"
        # data 不是物件或沒有 result：仍算成功，並標註，方便日後找出非標準格式的回應
        return "ok", "兌換成功", code, f"{msg}（data 內容不符）"
    if code in CODE_TABLE:
        label, kind = CODE_TABLE[code]
        return kind, label, code, msg
    return "unknown", f"未知（{code}）", code, msg


def redeem_once(session, cdkey, openid, token):
    """送出一次兌換，回傳 (kind, label, code, msg)。kind=auth 代表憑證疑似失效。"""
    url = build_signed_url(cdkey, openid, token)
    body = json.dumps(
        {"lang_type": LANG_TYPE, "role_info": {"game_id": GAME_ID}, "cdkey": cdkey},
        separators=(",", ":"),
    )
    try:
        resp = session.post(url, data=body, headers=HEADERS, timeout=REQUEST_TIMEOUT)
    except requests.RequestException as e:
        detail = sanitize(f"{type(e).__name__}: {e}", openid, token)
        return "error", "網路錯誤", "", detail[:120]

    if resp.status_code in (401, 403):
        return "auth", f"HTTP {resp.status_code}（憑證可能失效）", resp.status_code, ""
    try:
        data = resp.json()
        if not isinstance(data, dict):
            raise ValueError
    except ValueError:
        snippet = sanitize(resp.text[:80].replace("\n", " "), openid, token)
        return "unknown", f"未知（HTTP {resp.status_code}，非 JSON）", "", snippet
    if data.get("code") in AUTH_CODES:
        return "auth", "Token 失效（請重新匯入憑證）", data.get("code"), str(data.get("msg", ""))
    return classify(data)
