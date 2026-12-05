"""Hourly forecasts from Open-Meteo, batched and cached.

Points are snapped to a 0.1 degree grid (about 7 miles) so neighbouring
checkpoints and heatmap cells share cache entries. Each cache entry holds
the full 7-day hourly series for that grid point.

Units requested: wind in mph, precipitation in inches. Open-Meteo then
reports `rain`, `showers` and `snowfall` in inches for the preceding hour,
i.e. directly as in/hr. `snowfall` is snow depth, not water equivalent,
which is what the snow thresholds mean.
"""

from __future__ import annotations

import logging
import math
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone

from django.conf import settings
from django.core.cache import cache

from .http import RateLimited, UpstreamError, get_json

log = logging.getLogger(__name__)

GRID = 0.1
BATCH = 80
FORECAST_DAYS = 7
HOURLY = "wind_speed_10m,wind_gusts_10m,rain,showers,snowfall"


@dataclass
class Series:
    start: int  # unix seconds of the first hour (UTC)
    wind: list[float | None]
    gust: list[float | None]
    rain: list[float | None]  # rain + showers, in/hr
    snow: list[float | None]  # in/hr
    source: str = "Open-Meteo"

    @property
    def end(self) -> int:
        return self.start + (len(self.wind) - 1) * 3600


@dataclass
class Reading:
    wind_mph: float
    gust_mph: float
    rain_in_hr: float
    snow_in_hr: float
    available: bool = True


def snap(lat: float, lon: float) -> tuple[float, float]:
    return (round(round(lat / GRID) * GRID, 2), round(round(lon / GRID) * GRID, 2))


def _key(p: tuple[float, float]) -> str:
    return f"wx:{p[0]:.2f}:{p[1]:.2f}"


def _parse(item: dict) -> Series:
    h = item["hourly"]
    start = int(datetime.fromisoformat(h["time"][0]).replace(tzinfo=timezone.utc).timestamp())
    rain = [
        None if r is None and s is None else (r or 0.0) + (s or 0.0)
        for r, s in zip(h["rain"], h["showers"])
    ]
    return Series(start, h["wind_speed_10m"], h["wind_gusts_10m"], rain, h["snowfall"])


def _fetch_batch(points: list[tuple[float, float]]) -> list[Series]:
    params = {
        "latitude": ",".join(f"{p[0]:.2f}" for p in points),
        "longitude": ",".join(f"{p[1]:.2f}" for p in points),
        "hourly": HOURLY,
        "wind_speed_unit": "mph",
        "precipitation_unit": "inch",
        "timezone": "UTC",
        "forecast_days": FORECAST_DAYS,
    }
    data = get_json(settings.OPEN_METEO_URL, params, timeout=30)
    if isinstance(data, dict) and data.get("error"):
        raise UpstreamError(f"Open-Meteo: {data.get('reason', 'error')}")
    items = data if isinstance(data, list) else [data]
    if len(items) != len(points):
        raise UpstreamError("Open-Meteo returned a different number of locations than requested")
    return [_parse(i) for i in items]


# ---------------------------------------------------------------------------
# Fallback: MET Norway locationforecast. Open-Meteo's free tier limits calls per
# IP, and shared cloud IPs (like a free Render instance) can hit that limit
# because of other tenants. When Open-Meteo answers 429 we switch to MET Norway
# for a few minutes. MET has no separate snow field and no gusts in the compact
# product, so snow is derived from precipitation when the air is at or below
# 0.5 C (10:1 snow ratio) and gust is reported as the sustained wind. Gusts are
# not scored, so risk levels are unaffected by that.
# ---------------------------------------------------------------------------
MS_TO_MPH = 2.23694
MM_TO_IN = 1 / 25.4
SNOW_RATIO = 10.0
SNOW_MAX_C = 0.5
FALLBACK_SECONDS = 600
_open_meteo_blocked_until = 0.0


def _met_point(p: tuple[float, float]) -> Series:
    data = get_json(settings.MET_NO_URL, {"lat": f"{p[0]:.2f}", "lon": f"{p[1]:.2f}"}, timeout=20)
    try:
        steps = data["properties"]["timeseries"]
    except (TypeError, KeyError) as exc:
        raise UpstreamError("MET Norway returned an unexpected response") from exc
    pts = []  # (unix, wind_mph, temp_c, precip_mm_per_hr over [t, t+span), span_h)
    for st in steps:
        t = int(datetime.fromisoformat(st["time"].replace("Z", "+00:00")).timestamp())
        d = st["data"]
        inst = d["instant"]["details"]
        if "next_1_hours" in d:
            mm, span = d["next_1_hours"]["details"].get("precipitation_amount", 0.0), 1
        elif "next_6_hours" in d:
            mm, span = d["next_6_hours"]["details"].get("precipitation_amount", 0.0) / 6, 6
        else:
            mm, span = 0.0, 1
        pts.append((t, inst.get("wind_speed", 0.0) * MS_TO_MPH, inst.get("air_temperature", 5.0), mm, span))
    if not pts:
        raise UpstreamError("MET Norway returned no forecast steps")
    start = pts[0][0] - pts[0][0] % 3600
    n = (pts[-1][0] - start) // 3600 + 1
    wind: list[float | None] = [None] * n
    rain: list[float | None] = [0.0] * (n + 1)
    snow: list[float | None] = [0.0] * (n + 1)
    for (t0, w0, c0, mm, span), nxt in zip(pts, pts[1:] + [None]):
        i0 = (t0 - start) // 3600
        t1, w1 = (nxt[0], nxt[1]) if nxt else (t0, w0)
        steps_h = max(1, (t1 - t0) // 3600)
        for k in range(steps_h):
            if i0 + k < n:
                wind[i0 + k] = w0 + (w1 - w0) * k / steps_h
        # Open-Meteo convention: the value at hour H is the total for H-1..H
        for k in range(span):
            j = i0 + k + 1
            if j <= n:
                inch = mm * MM_TO_IN
                if c0 <= SNOW_MAX_C:
                    snow[j] = inch * SNOW_RATIO
                else:
                    rain[j] = inch
    wind[-1] = pts[-1][1]
    return Series(start, wind, list(wind), rain, snow, source="MET Norway")


def _met_batch(points: list[tuple[float, float]]) -> list[Series]:
    with ThreadPoolExecutor(max_workers=8) as pool:
        return list(pool.map(_met_point, points))


def _fetch_with_fallback(points: list[tuple[float, float]]) -> list[Series]:
    global _open_meteo_blocked_until
    if time.time() >= _open_meteo_blocked_until:
        try:
            return _fetch_batch(points)
        except RateLimited:
            _open_meteo_blocked_until = time.time() + FALLBACK_SECONDS
            log.warning("Open-Meteo rate limited; using MET Norway for %d s", FALLBACK_SECONDS)
    return _met_batch(points)


def series_for(points: list[tuple[float, float]]) -> dict[tuple[float, float], Series]:
    """Series for every (lat, lon) given, keyed by the snapped point."""
    snapped = list(dict.fromkeys(snap(*p) for p in points))
    found = cache.get_many([_key(p) for p in snapped])
    out = {p: found[_key(p)] for p in snapped if _key(p) in found}
    missing = [p for p in snapped if p not in out]
    if missing:
        batches = [missing[i : i + BATCH] for i in range(0, len(missing), BATCH)]
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(_fetch_with_fallback, batches))
        fresh = {}
        for batch, series_list in zip(batches, results):
            for p, s in zip(batch, series_list):
                out[p] = s
                fresh[_key(p)] = s
        cache.set_many(fresh, settings.WEATHER_CACHE_SECONDS)
    return out


def source_label(series: dict[tuple[float, float], Series]) -> str:
    """Which provider(s) supplied these series, e.g. "Open-Meteo" or "MET Norway"."""
    names = sorted({s.source for s in series.values()})
    return " + ".join(names) if names else "Open-Meteo"


def _val(arr: list[float | None], i: int) -> float | None:
    return arr[i] if 0 <= i < len(arr) else None


def reading_at(s: Series, t: float) -> Reading:
    """Forecast at unix time t.

    Wind is an instantaneous value, so it is interpolated between hours.
    Precipitation at hour H is the total for H-1..H, so the rate during the
    hour containing t is the value at ceil(t).
    """
    x = (t - s.start) / 3600
    i0 = math.floor(x)
    f = x - i0
    w0, w1 = _val(s.wind, i0), _val(s.wind, i0 + 1)
    g0, g1 = _val(s.gust, i0), _val(s.gust, i0 + 1)
    ip = math.ceil(x)
    rain, snow = _val(s.rain, ip), _val(s.snow, ip)
    if w0 is None or rain is None or snow is None:
        return Reading(0.0, 0.0, 0.0, 0.0, available=False)
    w1 = w0 if w1 is None else w1
    g0 = g0 or 0.0
    g1 = g0 if g1 is None else g1
    return Reading(w0 + (w1 - w0) * f, g0 + (g1 - g0) * f, rain, snow)


@dataclass(frozen=True)
class Storm:
    """A synthetic storm laid over the real forecast, for demos on calm days.

    Gaussian in space (radius_mi) and time (half_life_h around peak_ts),
    drifting east-north-east. It adds wind, snow and some rain.
    """

    lat: float
    lon: float
    peak_ts: float
    radius_mi: float = 70.0
    duration_h: float = 10.0
    drift_mph: float = 18.0
    max_wind_add: float = 50.0
    max_snow_add: float = 2.6
    max_rain_add: float = 0.35

    def center(self, t: float) -> tuple[float, float]:
        hours = (t - self.peak_ts) / 3600
        miles = self.drift_mph * hours
        # bearing ~70 degrees: mostly east, a little north
        dlat = miles * 0.34 / 69.0
        dlon = miles * 0.94 / (69.0 * math.cos(math.radians(self.lat)))
        return self.lat + dlat, self.lon + dlon

    def strength(self, lat: float, lon: float, t: float) -> float:
        clat, clon = self.center(t)
        dy = (lat - clat) * 69.0
        dx = (lon - clon) * 69.0 * math.cos(math.radians(clat))
        space = math.exp(-((dx * dx + dy * dy) / (self.radius_mi**2)))
        time = math.exp(-(((t - self.peak_ts) / 3600 / self.duration_h) ** 2))
        return space * time

    def apply(self, r: Reading, lat: float, lon: float, t: float) -> Reading:
        k = self.strength(lat, lon, t)
        if k < 1e-3:
            return r
        return Reading(
            wind_mph=r.wind_mph + self.max_wind_add * k,
            gust_mph=r.gust_mph + self.max_wind_add * 1.3 * k,
            rain_in_hr=r.rain_in_hr + self.max_rain_add * k,
            snow_in_hr=r.snow_in_hr + self.max_snow_add * k,
            available=r.available,
        )

    def as_dict(self) -> dict:
        return {"lat": round(self.lat, 4), "lon": round(self.lon, 4), "peak": int(self.peak_ts)}


def reading(series: dict[tuple[float, float], Series], lat: float, lon: float, t: float,
            storm: Storm | None = None) -> Reading:
    """Forecast for a point at time t, with the optional demo storm on top."""
    r = reading_at(series[snap(lat, lon)], t)
    return storm.apply(r, lat, lon, t) if storm else r
