from __future__ import annotations

import requests
from django.conf import settings


class UpstreamError(Exception):
    """An external API failed or returned something we cannot use."""


_session = requests.Session()
_session.headers.update({"User-Agent": settings.USER_AGENT})


def get_json(url: str, params: dict | None = None, timeout: float = 20) -> object:
    try:
        resp = _session.get(url, params=params, timeout=timeout)
    except requests.RequestException as exc:
        raise UpstreamError(f"Could not reach {url.split('/')[2]}: {exc.__class__.__name__}") from exc
    if resp.status_code == 429:
        raise UpstreamError(f"{url.split('/')[2]} is rate limiting requests; try again in a minute")
    if resp.status_code >= 500:
        raise UpstreamError(f"{url.split('/')[2]} returned {resp.status_code}")
    try:
        return resp.json()
    except ValueError as exc:
        raise UpstreamError(f"{url.split('/')[2]} returned a non-JSON response") from exc
