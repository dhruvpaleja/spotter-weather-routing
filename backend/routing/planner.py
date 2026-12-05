"""Builds the full answer for POST /api/routes.

geocode -> candidate routes -> checkpoints with ETAs -> weather at ETA ->
risk per checkpoint -> route summaries -> recommendation.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta

from . import geo
from .alternatives import find_routes
from .clients import geocode, weather
from .clients.osrm import RawRoute
from .recommend import miles_by_label, recommend, summarize
from .risk import RISK_LABELS, Risk, assess
from .timing import elapsed_with_hos, truck_segment_durations

ROUTE_LABELS = ("Route A", "Route B", "Route C")
GEOMETRY_STEP_MI = 0.25  # resolution of the geometry sent to the browser


@dataclass
class PlanRequest:
    origin: str
    destination: str
    departure: datetime
    load_lb: float
    interval_mi: int
    hos: bool = False
    scenario: str = "live"  # "live" or "storm" (synthetic demo storm)


@dataclass
class _Prepared:
    raw: RawRoute
    cum_mi: list[float]
    cum_drive_s: list[float]
    hos: bool

    @property
    def distance_mi(self) -> float:
        return self.cum_mi[-1]

    def elapsed(self, drive_s: float) -> float:
        return elapsed_with_hos(drive_s) if self.hos else drive_s

    @property
    def duration_s(self) -> float:
        return self.elapsed(self.cum_drive_s[-1])

    def at_mile(self, mile: float) -> tuple[geo.Coord, float]:
        """(point, elapsed seconds since departure) at a given mile."""
        point, i, f = geo.interpolate(self.raw.coords, self.cum_mi, mile)
        drive = self.cum_drive_s[i] + (self.cum_drive_s[i + 1] - self.cum_drive_s[i]) * f
        return point, self.elapsed(drive)


def _prepare(raw: RawRoute, hos: bool) -> _Prepared:
    cum_mi = geo.cumulative([d / geo.METERS_PER_MILE for d in raw.seg_dist_m])
    cum_drive = geo.cumulative(truck_segment_durations(raw.seg_dist_m, raw.seg_dur_s))
    return _Prepared(raw, cum_mi, cum_drive, hos)


def _demo_storm(fastest: _Prepared, dep_ts: float) -> weather.Storm:
    """Put the demo storm where the fastest route's truck will be at 45% of
    its trip, so the fastest route is the one that has to deal with it."""
    (lon, lat), elapsed = fastest.at_mile(fastest.distance_mi * 0.45)
    return weather.Storm(lat=lat, lon=lon, peak_ts=dep_ts + elapsed)


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def plan(req: PlanRequest) -> dict:
    with ThreadPoolExecutor(max_workers=2) as pool:
        o_future = pool.submit(geocode.resolve, req.origin)
        d_future = pool.submit(geocode.resolve, req.destination)
        origin, destination = o_future.result(), d_future.result()

    raws = find_routes((origin.lon, origin.lat), (destination.lon, destination.lat))
    routes = [_prepare(r, req.hos) for r in raws]
    dep_ts = req.departure.timestamp()

    # Checkpoints for every route first, so weather is fetched in one batch.
    samples: list[list[tuple[float, geo.Coord, float]]] = []
    for r in routes:
        marks = geo.sample_distances(r.distance_mi, req.interval_mi)
        samples.append([(m, *r.at_mile(m)) for m in marks])
    all_points = [(pt[1], pt[0]) for route in samples for _, pt, _ in route]
    series = weather.series_for(all_points)
    storm = _demo_storm(routes[0], dep_ts) if req.scenario == "storm" else None

    out_routes, summaries = [], []
    missing_forecast = 0
    for idx, (r, route_samples) in enumerate(zip(routes, samples)):
        route_id = chr(ord("A") + idx)
        label = ROUTE_LABELS[idx]
        marks = [m for m, _, _ in route_samples]
        coverage = geo.coverage_miles(marks)
        checkpoints, risks = [], []
        for n, ((mile, (lon, lat), elapsed), covers) in enumerate(zip(route_samples, coverage)):
            reading = weather.reading(series, lat, lon, dep_ts + elapsed, storm)
            a = assess(reading.wind_mph, reading.rain_in_hr, reading.snow_in_hr, req.load_lb)
            reasons = list(a.reasons)
            if not reading.available:
                missing_forecast += 1
                reasons = ["No forecast available for this ETA; treated as Low"]
            risks.append(a.risk)
            checkpoints.append(
                {
                    "index": n,
                    "lat": round(lat, 5),
                    "lon": round(lon, 5),
                    "mile": round(mile, 1),
                    "covers_mi": round(covers, 2),
                    "eta": _iso(req.departure + timedelta(seconds=elapsed)),
                    "hours_from_departure": round(elapsed / 3600, 2),
                    "wind_mph": round(reading.wind_mph, 1),
                    "gust_mph": round(reading.gust_mph, 1),
                    "rain_in_hr": round(reading.rain_in_hr, 3),
                    "snow_in_hr": round(reading.snow_in_hr, 3),
                    "risk": RISK_LABELS[a.risk],
                    "risk_score": int(a.risk),
                    "factors": {
                        "wind": RISK_LABELS[a.wind],
                        "rain": RISK_LABELS[a.rain],
                        "snow": RISK_LABELS[a.snow],
                    },
                    "reasons": reasons,
                    "forecast_available": reading.available,
                }
            )

        s = summarize(route_id, label, r.distance_mi, r.duration_s / 3600, risks, coverage)
        worst = max(checkpoints, key=lambda c: (c["risk_score"], c["wind_mph"]))
        if worst["risk_score"] >= Risk.MODERATE:
            s.worst_stretch = f"{worst['risk']} near mile {worst['mile']:.0f}: {worst['reasons'][0]}"
        summaries.append(s)

        keep = geo.thin(r.raw.coords, r.cum_mi, GEOMETRY_STEP_MI)
        out_routes.append(
            {
                "id": route_id,
                "label": label,
                "distance_mi": round(r.distance_mi, 1),
                "duration_h": round(r.duration_s / 3600, 2),
                "driving_h": round(r.cum_drive_s[-1] / 3600, 2),
                "arrival": _iso(req.departure + timedelta(seconds=r.duration_s)),
                "geometry": [[round(r.raw.coords[i][0], 5), round(r.raw.coords[i][1], 5)] for i in keep],
                "geometry_hours": [round(r.elapsed(r.cum_drive_s[i]) / 3600, 3) for i in keep],
                "checkpoints": checkpoints,
                "summary": {
                    "miles_by_risk": miles_by_label(s),
                    "avg_risk_score": round(s.avg_risk_score, 3),
                    "max_risk": RISK_LABELS[s.max_risk],
                    "has_no_travel": s.has_no_travel,
                    "worst_stretch": s.worst_stretch,
                },
            }
        )

    rec = recommend(summaries)
    warnings = list(rec.warnings)
    if missing_forecast:
        warnings.append(
            f"{missing_forecast} checkpoints fall outside the forecast window and were treated as Low."
        )
    for route in out_routes:
        route["recommended"] = route["id"] == rec.route_id
        route["rank"] = rec.ranking.index(route["id"]) + 1

    lons = [c[0] for route in out_routes for c in route["geometry"]]
    lats = [c[1] for route in out_routes for c in route["geometry"]]
    return {
        "origin": origin.as_dict(),
        "destination": destination.as_dict(),
        "departure": _iso(req.departure),
        "load_lb": req.load_lb,
        "interval_mi": req.interval_mi,
        "hos": req.hos,
        "scenario": req.scenario,
        "storm": storm.as_dict() if storm else None,
        "weather_source": weather.source_label(series),
        "routes": out_routes,
        "recommendation": {
            "route_id": rec.route_id,
            "ranking": rec.ranking,
            "explanation": rec.explanation,
            "warnings": warnings,
        },
        "bbox": [min(lons), min(lats), max(lons), max(lats)],
    }
