"""Getting up to three genuinely different routes.

OSRM often returns only one or two alternatives. When it does, we force
extra candidates through a waypoint pushed sideways from the midpoint of
the trip, trim any out-and-back spur the waypoint causes, and drop
candidates that mostly overlap a route we already have or that are far
longer than the fastest one.
"""

from __future__ import annotations

import logging
from collections import defaultdict

from .clients import osrm
from .clients.http import UpstreamError
from .geo import Coord, cumulative, haversine_mi, offset_point, overlap_fraction, thin

log = logging.getLogger(__name__)

MAX_ROUTES = 3
OVERLAP_LIMIT = 0.80  # candidates sharing more than this with a kept route are duplicates
MAX_DETOUR = 1.45  # candidates more than 45% slower than the fastest are dropped
DETOUR_OFFSETS = (0.12, -0.12, 0.25, -0.25)
SPUR_MATCH_MI = 0.04


def _thinned(r: osrm.RawRoute) -> list[Coord]:
    cum_mi = cumulative([d / 1609.344 for d in r.seg_dist_m])
    return [r.coords[i] for i in thin(r.coords, cum_mi, 0.5)]


def trim_spur(r: osrm.RawRoute) -> osrm.RawRoute:
    """Remove an out-and-back excursion around the forced waypoint.

    Finds the earliest point before the waypoint that the route comes back
    to after the waypoint, and cuts everything in between.
    """
    if r.via is None or len(r.coords) < 4:
        return r
    coords = r.coords
    v = min(range(len(coords)), key=lambda i: haversine_mi(coords[i], r.via))
    cell = 0.001
    after: dict[tuple[int, int], list[int]] = defaultdict(list)
    for j in range(v, len(coords)):
        after[(int(coords[j][0] // cell), int(coords[j][1] // cell))].append(j)

    def latest_match(p: Coord, tolerance: float, reach: int = 1) -> int:
        cx, cy = int(p[0] // cell), int(p[1] // cell)
        best = -1
        for dx in range(-reach, reach + 1):
            for dy in range(-reach, reach + 1):
                for j in after.get((cx + dx, cy + dy), ()):
                    if j > best and haversine_mi(p, coords[j]) <= tolerance:
                        best = j
        return best

    for i in range(0, v):
        best_j = latest_match(coords[i], SPUR_MATCH_MI)
        if best_j <= i + 1:
            continue
        # A road crossing also matches; a real spur retraces its way out.
        retraced = all(
            latest_match(coords[i + int((v - i) * f)], 0.1, reach=2) >= v for f in (0.25, 0.5, 0.75)
        )
        if retraced:
            joined = haversine_mi(coords[i], coords[best_j]) * 1609.344
            ratio = r.seg_dur_s[i] / r.seg_dist_m[i] if r.seg_dist_m[i] else 0.0
            seg_dist = r.seg_dist_m[:i] + [joined] + r.seg_dist_m[best_j:]
            seg_dur = r.seg_dur_s[:i] + [joined * ratio] + r.seg_dur_s[best_j:]
            new_coords = coords[: i + 1] + coords[best_j:]
            return osrm.RawRoute(new_coords, seg_dist, seg_dur, sum(seg_dist), sum(seg_dur), r.via)
    return r


def _is_new(candidate: list[Coord], kept: list[list[Coord]]) -> bool:
    for other in kept:
        if overlap_fraction(candidate, other) > OVERLAP_LIMIT and overlap_fraction(other, candidate) > OVERLAP_LIMIT:
            return False
    return True


def find_routes(origin: Coord, destination: Coord) -> list[osrm.RawRoute]:
    base = osrm.route([origin, destination], alternatives=3)
    if not base:
        raise UpstreamError("No drivable route found between those places")
    fastest = min(r.duration_s for r in base)

    kept: list[osrm.RawRoute] = []
    shapes: list[list[Coord]] = []

    def consider(r: osrm.RawRoute) -> None:
        if len(kept) >= MAX_ROUTES or r.duration_s > fastest * MAX_DETOUR:
            return
        shape = _thinned(r)
        if _is_new(shape, shapes):
            kept.append(r)
            shapes.append(shape)

    for r in base:
        consider(r)

    for frac in DETOUR_OFFSETS:
        if len(kept) >= MAX_ROUTES:
            break
        via = offset_point(origin, destination, frac)
        try:
            found = osrm.route([origin, via, destination])
        except UpstreamError as exc:
            log.info("detour via %s failed: %s", via, exc)
            continue
        for r in found:
            r.via = via
            consider(trim_spur(r))

    kept.sort(key=lambda r: r.duration_s)
    return kept
