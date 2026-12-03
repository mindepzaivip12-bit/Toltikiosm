import os
import random
import re
import time
import uuid
from dataclasses import dataclass, field
from typing import List, Optional

import requests

API_HOSTS = [
    "https://api16-normal-c-useast1a.tiktokv.com",
    "https://api16-normal-c-useast2a.tiktokv.com",
    "https://api16-normal-useast5.us.tiktokv.com",
]

WEB_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

UA_TEMPLATE = (
    "com.ss.android.ugc.trill/{vc} (Linux; U; Android {av}; {lang}_{region}; "
    "{device}; Build/{build}; Cronet/58.0.2991.0)"
)

DEVICES = [
    ("Pixel 4", "google", "10", "29", "QQ3A.200805.001", "1080*2340", "420"),
    ("SM-G975F", "samsung", "11", "30", "RP1A.200720.012", "1080*2280", "420"),
    ("Redmi Note 9S", "Xiaomi", "10", "29", "QKQ1.191215.002", "1080*2400", "395"),
    ("ONEPLUS A6013", "OnePlus", "11", "30", "RQ3A.210805.001", "1080*2340", "420"),
    ("iPhone 12", "Apple", "14.6", "27", "18G84", "1170*2532", "460"),
]

REGIONS = ["US", "VN", "TH", "ID", "PH", "MY", "GB", "CA", "AU"]
LANGS = ["en", "vi", "th", "in", "en", "en", "en", "en", "en"]
TIMEZONES = [
    ("America/New_York", "-14400", "EDT"),
    ("Asia/Ho_Chi_Minh", "25200", "ICT"),
    ("Asia/Bangkok", "25200", "ICT"),
    ("Asia/Manila", "28800", "PST"),
    ("Asia/Jakarta", "25200", "WIB"),
    ("Europe/London", "3600", "BST"),
]


def build_device_params(seed: Optional[int] = None) -> dict:
    rnd = random.Random(seed) if seed is not None else random
    dev, brand, av, api, build, res, dpi = rnd.choice(DEVICES)
    region = rnd.choice(REGIONS)
    lang = rnd.choice(LANGS)
    tz, off, abbr = rnd.choice(TIMEZONES)
    vc = "2613"
    return {
        "device_platform": "android", "os": "android", "ssmix": "a",
        "cdid": str(uuid.UUID(int=rnd.getrandbits(128))),
        "channel": "googleplay", "aid": "1233", "app_name": "trill",
        "version_code": vc, "version_name": "26.1.3",
        "manifest_version_code": vc, "update_version_code": vc + "03",
        "resolution": res, "dpi": dpi, "device_type": dev, "device_brand": brand,
        "language": lang, "os_api": api, "os_version": av, "ac": "wifi",
        "is_pad": "0", "app_type": "normal", "sys_region": region,
        "timezone_name": tz, "timezone_offset": off, "timezone_ab": abbr,
        "host_abi": "arm64-v8a", "locale": lang, "ac2": "wifi", "uoo": "1",
        "op_region": region, "carrier_region": region, "app_language": lang,
        "carrier_region_v2": "310", "build_number": "26.1.3", "region": region,
        "iid": str(rnd.randrange(10 ** 18, 10 ** 19)),
        "device_id": str(rnd.randrange(10 ** 18, 10 ** 19)),
        "openudid": "".join(rnd.choice("0123456789abcdef") for _ in range(16)),
        "_rticket": str(int(time.time() * 1000)),
        "ts": str(int(time.time())),
    }


def build_headers(params: dict, seed: Optional[int] = None) -> dict:
    ua = UA_TEMPLATE.format(
        vc=params["version_code"], av=params["os_version"],
        lang=params["language"], region=params["sys_region"].lower(),
        device=params["device_type"], build=params.get("build_number", "QQ3A.200805.001"),
    )
    if params["device_brand"] == "Apple":
        ua = f"com.ss.android.ugc.trill/261303 (iPhone; iOS {params['os_version']}; Scale/3.00)"
    return {
        "User-Agent": ua, "Accept-Encoding": "gzip, deflate",
        "Accept": "application/json", "Connection": "keep-alive",
        "x-tt-store-region": params["region"], "x-tt-store-region-src": "did",
        "sdk-version": "2", "passport-sdk-version": "19",
        "x-argus": "", "x-gorgon": "",
        "x-khronos": str(int(time.time())), "x-ladon": "",
        "X-SS-REQ-TICKET": str(int(time.time() * 1000)),
        "Host": "api16-normal-c-useast1a.tiktokv.com",
    }


POST_RE = re.compile(r"/(?:video|photo|v)/(\d{8,25})")
ID_RE = re.compile(r"(\d{17,21})")


def resolve_link(url: str, timeout: int = 15) -> str:
    if not url.startswith("http"):
        url = "https://" + url
    try:
        r = requests.get(url, allow_redirects=True, timeout=timeout,
                         headers={"User-Agent": WEB_UA})
        return r.url or url
    except Exception:
        return url


def extract_aweme_id(url: str, timeout: int = 15):
    full = resolve_link(url, timeout)
    m = POST_RE.search(full)
    if m:
        return m.group(1), ("photo" if "/photo/" in full else "video"), full
    m = ID_RE.search(full)
    if m:
        return m.group(1), "unknown", full
    try:
        r = requests.get(full, timeout=timeout, headers={"User-Agent": "Mozilla/5.0"})
        m = POST_RE.search(r.text)
        if m:
            kind = "photo" if "/photo/" in r.text[:200000] else "video"
            return m.group(1), kind, full
        m = ID_RE.search(r.text)
        if m:
            return m.group(1), "unknown", full
    except Exception:
        pass
    raise ValueError("Không tìm được ID bài viết trong link này.")


@dataclass
class Session:
    proxy: Optional[str] = None
    seed: Optional[int] = None
    timeout: int = 15
    params: dict = field(default_factory=dict)
    headers: dict = field(default_factory=dict)
    http: requests.Session = field(default_factory=requests.Session)

    def __post_init__(self):
        self.params = build_device_params(self.seed)
        self.headers = build_headers(self.params, self.seed)
        if self.proxy:
            self.http.proxies = {"http": self.proxy, "https": self.proxy}
        self.http.headers.update(self.headers)

    def refresh(self):
        self.params = build_device_params()
        self.headers = build_headers(self.params)
        self.http.headers.update(self.headers)

    def host(self):
        return random.choice(API_HOSTS)

    def query(self, extra=None):
        p = dict(self.params)
        p["_rticket"] = str(int(time.time() * 1000))
        p["ts"] = str(int(time.time()))
        if extra:
            p.update(extra)
        return p


def fetch_info(sess: Session, aweme_id: str, url: Optional[str] = None) -> dict:
    last_err = "unknown"
    for host in API_HOSTS:
        q = sess.query({"aweme_id": aweme_id, "count": "1", "version_code": "2613"})
        try:
            r = sess.http.get(f"{host}/aweme/v1/feed/", params=q, timeout=sess.timeout)
            if r.status_code != 200:
                last_err = f"http{r.status_code}"
                continue
            data = r.json()
        except Exception as exc:
            last_err = type(exc).__name__
            continue
        detail = data.get("aweme_detail")
        if not detail and data.get("aweme_list"):
            detail = list(data["aweme_list"])[0]
        if not detail:
            last_err = data.get("status_msg") or "khong co du lieu"
            continue
        stats = detail.get("statistics", {}) or {}
        author = detail.get("author", {}) or {}
        return {
            "id": detail.get("aweme_id"),
            "desc": (detail.get("desc") or "")[:90],
            "author": author.get("unique_id") or author.get("nickname"),
            "views": int(stats.get("play_count", 0) or 0),
            "likes": int(stats.get("digg_count", 0) or 0),
            "comments": int(stats.get("comment_count", 0) or 0),
            "images": len((detail.get("image_post_info", {}) or {}).get("images", []) or []),
            "src": "api",
        }

    web = fetch_info_web(url or aweme_id, sess)
    if web:
        return web
    return {"error": last_err}


def fetch_info_web(url: str, sess: Session) -> Optional[dict]:
    if url.isdigit():
        url = f"https://www.tiktok.com/@i/video/{url}"
    try:
        r = sess.http.get(url, timeout=sess.timeout,
                          headers={"User-Agent": WEB_UA, "Accept-Language": "en-US,en;q=0.9"})
    except Exception:
        return None
    if r.status_code != 200:
        return None
    t = r.text

    def grab(*pats):
        for p in pats:
            m = re.search(p, t)
            if m:
                try:
                    return int(m.group(1))
                except (ValueError, IndexError):
                    continue
        return None

    views = grab(r'"playCount":(\d+)', r'"play_count":(\d+)')
    if views is None:
        return None
    likes = grab(r'"diggCount":(\d+)', r'"digg_count":(\d+)') or 0
    comments = grab(r'"commentCount":(\d+)', r'"comment_count":(\d+)') or 0
    author = None
    m = re.search(r'"uniqueId":"([\w.\-]+)"', t)
    if m:
        author = m.group(1)
    return {"id": None, "desc": "", "author": author, "views": views,
            "likes": likes, "comments": comments, "images": 0, "src": "web"}


def play_once(sess: Session, aweme_id: str):
    url = f"{sess.host()}/aweme/v1/aweme/stats/"
    q = sess.query({"item_id": aweme_id, "play_delta": "1"})
    body = {"item_id": aweme_id, "play_delta": "1"}
    try:
        r = sess.http.post(
            url, params=q, data=body, timeout=sess.timeout,
            headers={"Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                     "Accept": "application/json"},
        )
        if r.status_code != 200:
            return False, f"http{r.status_code}"
        try:
            j = r.json()
        except Exception:
            return False, "badjson"
        code = j.get("status_code", j.get("statusCode", -1))
        if code in (0, 200):
            return True, ""
        return False, f"code{code}"
    except requests.exceptions.ProxyError:
        return False, "proxy"
    except requests.exceptions.Timeout:
        return False, "timeout"
    except Exception as exc:
        return False, type(exc).__name__
