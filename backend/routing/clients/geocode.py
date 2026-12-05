"""Free-text place -> coordinates, via Photon (OpenStreetMap data)."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass

from django.conf import settings
from django.core.cache import cache

from .http import UpstreamError, get_json

LATLON = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


@dataclass(frozen=True)
class Place:
    name: str
    lat: float
    lon: float

    def as_dict(self) -> dict:
        return {"name": self.name, "lat": self.lat, "lon": self.lon}


def _label(props: dict) -> str:
    parts = [props.get("name"), props.get("state"), props.get("countrycode")]
    if props.get("city") and props.get("city") != props.get("name"):
        parts.insert(1, props["city"])
    seen, out = set(), []
    for p in parts:
        if p and p not in seen:
            seen.add(p)
            out.append(p)
    return ", ".join(out)


def search(query: str, limit: int = 5) -> list[Place]:
    query = query.strip()
    if not query:
        return []
    m = LATLON.match(query)
    if m:
        lat, lon = float(m.group(1)), float(m.group(2))
        if -90 <= lat <= 90 and -180 <= lon <= 180:
            return [Place(name=f"{lat:.4f}, {lon:.4f}", lat=lat, lon=lon)]

    key = "geo:%d:%s" % (limit, hashlib.sha1(query.lower().encode()).hexdigest())
    hit = cache.get(key)
    if hit is not None:
        return hit
    data = get_json(f"{settings.PHOTON_URL}/api/", {"q": query, "limit": limit, "lang": "en"}, timeout=10)
    places = []
    for f in (data or {}).get("features", []):
        lon, lat = f["geometry"]["coordinates"][:2]
        places.append(Place(name=_label(f.get("properties", {})), lat=lat, lon=lon))
    cache.set(key, places, 24 * 3600)
    return places


def resolve(query: str) -> Place:
    places = search(query, limit=1)
    if not places:
        raise UpstreamError(f'Could not find a place called "{query}"')
    return places[0]
