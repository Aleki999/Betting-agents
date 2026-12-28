"""Shared HTTP helper. Errors name the site only: request URLs can hold an API key."""
import time
from typing import Any
from urllib.parse import urlsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

session = requests.Session()
session.mount("https://", HTTPAdapter(max_retries=Retry(
    total=3, backoff_factor=1, status_forcelist=(500, 502, 503, 504), raise_on_status=False)))


MAX_THROTTLED = 20   # tries while a server says "too many requests"
MAX_WAIT = 60.0      # seconds; a longer requested wait counts as a failure


class FeedError(RuntimeError):
    pass


def _requested_wait(headers) -> float:
    value = headers.get("Retry-After") or headers.get("x-ratelimit-reset") or "3"
    try:
        return max(float(value), 1.0)
    except ValueError:  # an HTTP date
        return 10.0


def _get(url: str, params: dict | None) -> requests.Response:
    site = urlsplit(url).hostname
    for _ in range(MAX_THROTTLED):
        try:
            r = session.get(url, params=params, timeout=20)
        except requests.RequestException as e:
            raise FeedError(f"{site}: {type(e).__name__}") from None
        if r.status_code != 429:
            break
        wait = _requested_wait(r.headers)
        if wait > MAX_WAIT:
            break
        time.sleep(wait)
    if not r.ok:
        raise FeedError(f"{site}: HTTP {r.status_code}")
    return r


def get_json(url: str, params: dict | None = None) -> Any:
    r = _get(url, params)
    try:
        return r.json()
    except ValueError:
        raise FeedError(f"{urlsplit(url).hostname}: reply was not JSON") from None


def get_text(url: str) -> str:
    return _get(url, None).content.decode("utf-8-sig", errors="replace")
