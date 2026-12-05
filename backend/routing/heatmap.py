"""Forecast grid for the corridor heatmap.

The browser asks once per route plan and gets every hour from 0 to 48 for
every grid cell, so the time slider never has to hit the network.

Rows are spaced evenly in Web Mercator rather than in latitude. The map
draws the grid as an image stretched between four corners in Mercator
space, so this keeps each sample at the centre of its pixel.
"""

from __future__ import annotations

import math
from datetime import datetime

from .clients import weather
from .risk import rain_index, risk_index, snow_index, wind_index

MAX_CELLS = 150
MIN_STEP_DEG = 0.3
PAD_DEG = 0.6


def _merc_y(lat: float) -> float:
    return math.log(math.tan(math.pi / 4 + math.radians(lat) / 2))


def _lat(y: float) -> float:
    return math.degrees(2 * math.atan(math.exp(y)) - math.pi / 2)


def grid(bbox: tuple[float, float, float, float]) -> dict:
    west, south, east, north = bbox
    west, east = west - PAD_DEG, east + PAD_DEG
    south, north = max(-80.0, south - PAD_DEG), min(80.0, north + PAD_DEG)

    width_deg = east - west
    y_s, y_n = _merc_y(south), _merc_y(north)
    height_deg = math.degrees(y_n - y_s)  # Mercator height in "degree" units, same scale as lon
    step = max(MIN_STEP_DEG, math.sqrt(width_deg * height_deg / MAX_CELLS))
    cols = max(2, math.ceil(width_deg / step))
    rows = max(2, math.ceil(height_deg / step))

    dx = width_deg / cols
    dy = (y_n - y_s) / rows
    lons = [west + dx * (c + 0.5) for c in range(cols)]
    lats = [_lat(y_n - dy * (r + 0.5)) for r in range(rows)]  # row 0 is the northern edge
    return {
        "cols": cols,
        "rows": rows,
        "lons": [round(x, 4) for x in lons],
        "lats": [round(x, 4) for x in lats],
        # image corners: top-left, top-right, bottom-right, bottom-left
        "corners": [[west, north], [east, north], [east, south], [west, south]],
    }


def build(
    bbox: tuple[float, float, float, float],
    start: datetime,
    hours: int,
    load_lb: float,
    storm: weather.Storm | None = None,
) -> dict:
    g = grid(bbox)
    cells = [(lat, lon) for lat in g["lats"] for lon in g["lons"]]
    series = weather.series_for(cells)
    start_ts = start.timestamp()

    layers = {k: [] for k in ("risk", "wind", "rain", "snow")}
    values = {k: [] for k in ("wind_mph", "rain_in_hr", "snow_in_hr")}
    available = []
    for h in range(hours + 1):
        t = start_ts + h * 3600
        row = {k: [] for k in layers}
        vrow = {k: [] for k in values}
        ok = True
        for lat, lon in cells:
            rd = weather.reading(series, lat, lon, t, storm)
            ok = ok and rd.available
            row["risk"].append(round(risk_index(rd.wind_mph, rd.rain_in_hr, rd.snow_in_hr, load_lb), 3))
            row["wind"].append(round(wind_index(rd.wind_mph, load_lb), 3))
            row["rain"].append(round(rain_index(rd.rain_in_hr), 3))
            row["snow"].append(round(snow_index(rd.snow_in_hr), 3))
            vrow["wind_mph"].append(round(rd.wind_mph, 1))
            vrow["rain_in_hr"].append(round(rd.rain_in_hr, 3))
            vrow["snow_in_hr"].append(round(rd.snow_in_hr, 3))
        for k in layers:
            layers[k].append(row[k])
        for k in values:
            values[k].append(vrow[k])
        available.append(ok)

    return {
        **g,
        "start": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "hours": hours,
        "weather_source": weather.source_label(series),
        "load_lb": load_lb,
        "layers": layers,
        "values": values,
        "available": available,
    }
