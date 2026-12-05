"""Small geometry helpers on [lon, lat] coordinate lists. Pure functions."""

from __future__ import annotations

import math
from bisect import bisect_left
from collections import defaultdict

EARTH_RADIUS_MI = 3958.7613
METERS_PER_MILE = 1609.344

Coord = tuple[float, float]  # (lon, lat)


def haversine_mi(a: Coord, b: Coord) -> float:
    lon1, lat1, lon2, lat2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_MI * math.asin(min(1.0, math.sqrt(h)))


def cumulative(values: list[float]) -> list[float]:
    """[a, b, c] -> [0, a, a+b, a+b+c]."""
    out = [0.0]
    for v in values:
        out.append(out[-1] + v)
    return out


def interpolate(coords: list[Coord], cum: list[float], target: float) -> tuple[Coord, int, float]:
    """Point at `target` along a polyline whose cumulative measure is `cum`.

    Returns (point, segment index, fraction along that segment). `cum` can be
    distance or time; it only has to be non-decreasing.
    """
    if target <= cum[0]:
        return coords[0], 0, 0.0
    if target >= cum[-1]:
        return coords[-1], len(coords) - 2, 1.0
    i = bisect_left(cum, target) - 1
    i = max(0, min(i, len(coords) - 2))
    span = cum[i + 1] - cum[i]
    f = 0.0 if span <= 0 else (target - cum[i]) / span
    a, b = coords[i], coords[i + 1]
    return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f), i, f


def sample_distances(total: float, every: float) -> list[float]:
    """0, every, 2*every, ..., total (the destination is always included)."""
    if total <= 0:
        return [0.0]
    out = [0.0]
    d = every
    while d < total - 1e-6:
        out.append(d)
        d += every
    out.append(total)
    return out


def coverage_miles(marks: list[float]) -> list[float]:
    """Miles of road each sample stands for, using midpoints between samples.

    The values always sum to marks[-1] - marks[0].
    """
    n = len(marks)
    if n == 1:
        return [0.0]
    out = []
    for i in range(n):
        lo = marks[0] if i == 0 else (marks[i - 1] + marks[i]) / 2
        hi = marks[-1] if i == n - 1 else (marks[i] + marks[i + 1]) / 2
        out.append(hi - lo)
    return out


def offset_point(a: Coord, b: Coord, fraction_of_length: float) -> Coord:
    """Midpoint of a-b pushed sideways by fraction_of_length * |a-b|.

    Positive goes to the left of the a->b direction. Works in a local
    equirectangular frame, which is fine at the scale of a detour waypoint.
    """
    mid_lat = (a[1] + b[1]) / 2
    kx = math.cos(math.radians(mid_lat))
    dx, dy = (b[0] - a[0]) * kx, b[1] - a[1]
    mx, my = (a[0] + b[0]) / 2, mid_lat
    return (mx - dy * fraction_of_length / kx, my + dx * fraction_of_length)


def thin(coords: list[Coord], cum: list[float], min_step: float) -> list[int]:
    """Indices of a thinned polyline keeping points at least min_step apart
    (in the units of cum), always keeping the first and last point."""
    keep = [0]
    last = cum[0]
    for i in range(1, len(coords) - 1):
        if cum[i] - last >= min_step:
            keep.append(i)
            last = cum[i]
    if len(coords) > 1:
        keep.append(len(coords) - 1)
    return keep


def overlap_fraction(a: list[Coord], b: list[Coord], tolerance_mi: float = 1.5) -> float:
    """Share of points in `a` lying within tolerance of some point of `b`.

    Uses a coarse spatial hash so it stays fast on long routes.
    """
    if not a or not b:
        return 0.0
    cell = tolerance_mi / 69.0  # degrees of latitude per tolerance
    grid: dict[tuple[int, int], list[Coord]] = defaultdict(list)
    for p in b:
        grid[(int(p[0] // cell), int(p[1] // cell))].append(p)
    hits = 0
    for p in a:
        cx, cy = int(p[0] // cell), int(p[1] // cell)
        found = False
        for dx in (-2, -1, 0, 1, 2):
            for dy in (-1, 0, 1):
                for q in grid.get((cx + dx, cy + dy), ()):
                    if haversine_mi(p, q) <= tolerance_mi:
                        found = True
                        break
                if found:
                    break
            if found:
                break
        hits += found
    return hits / len(a)
