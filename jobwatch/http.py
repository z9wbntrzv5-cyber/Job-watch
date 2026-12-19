"""Shared HTTP session: retries, polite delay, one User-Agent."""
from __future__ import annotations

import time

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

_session: requests.Session | None = None
_settings = {"timeout": 25, "delay": 1.0, "ua": "nerc-job-watch/1.0"}
_last_call = 0.0

BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


def configure(timeout: float, delay: float, user_agent: str) -> None:
    _settings.update(timeout=timeout, delay=delay, ua=user_agent)


def session() -> requests.Session:
    global _session
    if _session is None:
        s = requests.Session()
        retry = Retry(
            total=2, connect=1, read=1, backoff_factor=1.5,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset(["GET", "POST"]),
        )
        s.mount("https://", HTTPAdapter(max_retries=retry))
        s.mount("http://", HTTPAdapter(max_retries=retry))
        s.headers.update({"User-Agent": BROWSER_UA, "Accept-Language": "en-US,en;q=0.9"})
        _session = s
    return _session


def _throttle() -> None:
    global _last_call
    wait = _settings["delay"] - (time.monotonic() - _last_call)
    if wait > 0:
        time.sleep(wait)
    _last_call = time.monotonic()


_plain: requests.Session | None = None


def request_once(method: str, url: str, **kw) -> requests.Response:
    """One attempt, no retries, no raise: lets callers spot 403/429 blocks quickly."""
    global _plain
    if _plain is None:
        _plain = requests.Session()
        _plain.headers.update(session().headers)
    _throttle()
    kw.setdefault("timeout", _settings["timeout"])
    return _plain.request(method, url, **kw)


def get(url: str, **kw) -> requests.Response:
    _throttle()
    kw.setdefault("timeout", _settings["timeout"])
    r = session().get(url, **kw)
    r.raise_for_status()
    return r


def post(url: str, **kw) -> requests.Response:
    _throttle()
    kw.setdefault("timeout", _settings["timeout"])
    r = session().post(url, **kw)
    r.raise_for_status()
    return r
