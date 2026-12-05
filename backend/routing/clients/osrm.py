"""Driving routes from the public OSRM server."""

from __future__ import annotations

from dataclasses import dataclass

from django.conf import settings
from django.core.cache import cache

from ..geo import METERS_PER_MILE, Coord, haversine_mi
from .http import UpstreamError, get_json


@dataclass
class RawRoute:
    coords: list[Coord]
    seg_dist_m: list[float]  # one entry per consecutive coordinate pair
    seg_dur_s: list[float]
    distance_m: float
    duration_s: float
    via: Coord | None = None  # set for routes we forced through a detour waypoint


def _segments(route: dict, coords: list[Coord]) -> tuple[list[float], list[float]]:
    dist: list[float] = []
    dur: list[float] = []
    for leg in route.get("legs", []):
        ann = leg.get("annotation") or {}
        dist += ann.get("distance", [])
        dur += ann.get("duration", [])
    if len(dist) == len(coords) - 1 and len(dur) == len(dist):
        return dist, dur
    # Annotation does not line up with the geometry (can happen on multi-leg
    # routes). Rebuild from geometry and spread the total time by distance.
    dist = [haversine_mi(coords[i], coords[i + 1]) * METERS_PER_MILE for i in range(len(coords) - 1)]
    total = sum(dist) or 1.0
    dur = [route["duration"] * d / total for d in dist]
    return dist, dur


def route(waypoints: list[Coord], alternatives: int = 0) -> list[RawRoute]:
    path = ";".join(f"{lon:.5f},{lat:.5f}" for lon, lat in waypoints)
    key = f"osrm:{alternatives}:{path}"
    hit = cache.get(key)
    if hit is not None:
        return hit
    params = {
        "overview": "full",
        "geometries": "geojson",
        "steps": "false",
        "annotations": "distance,duration",
        "alternatives": str(alternatives) if alternatives else "false",
    }
    data = get_json(f"{settings.OSRM_URL}/route/v1/driving/{path}", params, timeout=30)
    if not isinstance(data, dict) or data.get("code") != "Ok":
        msg = data.get("message") if isinstance(data, dict) else None
        raise UpstreamError(f"No drivable route found{': ' + msg if msg else ''}")
    out = []
    for r in data.get("routes", []):
        coords = [(c[0], c[1]) for c in r["geometry"]["coordinates"]]
        if len(coords) < 2:
            continue
        dist, dur = _segments(r, coords)
        out.append(RawRoute(coords, dist, dur, r["distance"], r["duration"]))
    cache.set(key, out, 6 * 3600)
    return out
