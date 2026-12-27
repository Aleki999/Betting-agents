"""Shared HTTP helper. Errors name the site only: request URLs can hold an API key."""
from typing import Any
from urllib.parse import urlsplit

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

session = requests.Session()
session.mount("https://", HTTPAdapter(max_retries=Retry(
    total=3, backoff_factor=1, status_forcelist=(429, 500, 502, 503, 504), raise_on_status=False)))


class FeedError(RuntimeError):
    pass


def get_json(url: str, params: dict | None = None) -> Any:
    site = urlsplit(url).hostname
    try:
        r = session.get(url, params=params, timeout=20)
    except requests.RequestException as e:
        raise FeedError(f"{site}: {type(e).__name__}") from None
    if not r.ok:
        raise FeedError(f"{site}: HTTP {r.status_code}")
    try:
        return r.json()
    except ValueError:
        raise FeedError(f"{site}: reply was not JSON") from None
