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

import math
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone

from django.conf import settings
from django.core.cache import cache

from .http import UpstreamError, get_json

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


def series_for(points: list[tuple[float, float]]) -> dict[tuple[float, float], Series]:
    """Series for every (lat, lon) given, keyed by the snapped point."""
    snapped = list(dict.fromkeys(snap(*p) for p in points))
    found = cache.get_many([_key(p) for p in snapped])
    out = {p: found[_key(p)] for p in snapped if _key(p) in found}
    missing = [p for p in snapped if p not in out]
    if missing:
        batches = [missing[i : i + BATCH] for i in range(0, len(missing), BATCH)]
        with ThreadPoolExecutor(max_workers=4) as pool:
            results = list(pool.map(_fetch_batch, batches))
        fresh = {}
        for batch, series_list in zip(batches, results):
            for p, s in zip(batch, series_list):
                out[p] = s
                fresh[_key(p)] = s
        cache.set_many(fresh, settings.WEATHER_CACHE_SECONDS)
    return out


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
