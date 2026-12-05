from __future__ import annotations

import requests
from django.conf import settings


class UpstreamError(Exception):
    """An external API failed or returned something we cannot use."""


class RateLimited(UpstreamError):
    """The external API answered 429."""


_session = requests.Session()
_adapter = requests.adapters.HTTPAdapter(pool_connections=8, pool_maxsize=32)
_session.mount("https://", _adapter)
_session.mount("http://", _adapter)
_session.headers.update({"User-Agent": settings.USER_AGENT})


def get_json(url: str, params: dict | None = None, timeout: float = 20) -> object:
    try:
        resp = _session.get(url, params=params, timeout=timeout)
    except requests.RequestException as exc:
        raise UpstreamError(f"Could not reach {url.split('/')[2]}: {exc.__class__.__name__}") from exc
    if resp.status_code == 429:
        raise RateLimited(f"{url.split('/')[2]} is rate limiting requests; try again in a minute")
    if 400 < resp.status_code < 500:
        raise UpstreamError(f"{url.split('/')[2]} returned {resp.status_code}")
    if resp.status_code >= 500:
        raise UpstreamError(f"{url.split('/')[2]} returned {resp.status_code}")
    try:
        return resp.json()
    except ValueError as exc:
        raise UpstreamError(f"{url.split('/')[2]} returned a non-JSON response") from exc
