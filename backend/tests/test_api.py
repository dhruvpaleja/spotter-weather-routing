"""End-to-end API tests with the three upstream services faked.

The fake world: a trip due north along lon -100 from lat 30 to lat 40.
A band of 48 mph wind sits on that straight line (within 0.4 deg of
lon -100) between lat 34 and 36, so the direct route is No Travel for a 35,000 lb load and the planner
has to pick one of the detours it synthesises.
"""

import time
from unittest.mock import patch

import pytest
from django.core.cache import cache
from django.test import Client
from django.utils import timezone

from routing.clients import osrm
from routing.clients.weather import Series
from routing.geo import METERS_PER_MILE, haversine_mi


def _line(a, b, step=0.02):
    n = max(2, int(max(abs(b[0] - a[0]), abs(b[1] - a[1])) / step))
    return [(a[0] + (b[0] - a[0]) * i / n, a[1] + (b[1] - a[1]) * i / n) for i in range(n + 1)]


def fake_route(waypoints, alternatives=0):
    coords = []
    for a, b in zip(waypoints, waypoints[1:]):
        seg = _line(a, b)
        coords += seg if not coords else seg[1:]
    dist = [haversine_mi(coords[i], coords[i + 1]) * METERS_PER_MILE for i in range(len(coords) - 1)]
    dur = [d / (60 * METERS_PER_MILE / 3600) for d in dist]  # 60 mph
    return [osrm.RawRoute(coords, dist, dur, sum(dist), sum(dur))]


def fake_weather(points):
    start = int(time.time() // 3600 * 3600) - 3600
    out = []
    for lat, lon in points:
        windy = 34 <= lat <= 36 and abs(lon + 100) < 0.4
        n = 200
        out.append(Series(start, [48.0 if windy else 8.0] * n, [60.0 if windy else 12.0] * n, [0.0] * n, [0.0] * n))
    return out


@pytest.fixture(autouse=True)
def fakes():
    cache.clear()
    with patch("routing.clients.osrm.route", side_effect=fake_route), patch(
        "routing.alternatives.osrm.route", side_effect=fake_route
    ), patch("routing.clients.weather._fetch_batch", side_effect=fake_weather):
        yield


def post(payload):
    return Client().post("/api/routes", payload, content_type="application/json")


BASE = {"origin": "30,-100", "destination": "40,-100", "load_lb": 35000, "interval_mi": 10}


def test_routes_avoid_the_no_travel_band():
    resp = post(BASE)
    assert resp.status_code == 200, resp.content
    data = resp.json()
    routes = {r["id"]: r for r in data["routes"]}
    assert 2 <= len(routes) <= 3

    direct = routes["A"]  # fastest, straight through the wind band
    assert direct["summary"]["has_no_travel"]
    assert direct["summary"]["miles_by_risk"]["No Travel"] > 100

    rec = data["recommendation"]
    assert rec["route_id"] != "A"
    assert routes[rec["route_id"]]["recommended"] is True
    assert "No Travel" in rec["explanation"]


def test_checkpoints_carry_weather_eta_and_reasons():
    data = post(BASE).json()
    cps = data["routes"][0]["checkpoints"]
    assert cps[0]["mile"] == 0 and cps[0]["hours_from_departure"] == 0
    assert all(b["mile"] - a["mile"] <= 10.01 for a, b in zip(cps, cps[1:]))
    windy = [c for c in cps if c["risk"] == "No Travel"]
    assert windy and "35,000 lb" in windy[0]["reasons"][0]
    # ETA grows with distance at the 60 mph fake speed
    assert cps[6]["hours_from_departure"] == pytest.approx(60 / 60, abs=0.05)


def test_light_load_is_only_severe():
    data = post({**BASE, "load_lb": 20000}).json()
    direct = next(r for r in data["routes"] if r["id"] == "A")
    assert direct["summary"]["max_risk"] == "Severe"
    assert not direct["summary"]["has_no_travel"]


def test_miles_by_risk_add_up_to_route_length():
    for r in post(BASE).json()["routes"]:
        assert sum(r["summary"]["miles_by_risk"].values()) == pytest.approx(r["distance_mi"], abs=0.5)


def test_hos_adds_rest_time():
    plain = post(BASE).json()["routes"][0]
    hos = post({**BASE, "hos": True}).json()["routes"][0]
    assert plain["driving_h"] > 11  # 690 mi at 60 mph
    assert hos["duration_h"] == pytest.approx(plain["duration_h"] + 10.5, abs=0.05)


def test_validation_errors():
    assert post({**BASE, "interval_mi": 7}).status_code == 400
    assert post({**BASE, "destination": "30,-100"}).status_code == 400
    late = (timezone.now() + timezone.timedelta(days=5)).isoformat()
    assert post({**BASE, "departure": late}).status_code == 400


def test_heatmap_grid_shape():
    resp = Client().get("/api/heatmap", {"bbox": "-101,30,-99,40", "hours": 48, "load_lb": 35000})
    assert resp.status_code == 200, resp.content
    h = resp.json()
    cells = h["cols"] * h["rows"]
    assert len(h["layers"]["risk"]) == 49
    assert all(len(frame) == cells for frame in h["layers"]["risk"])
    assert max(h["layers"]["risk"][0]) == 4.0  # the wind band shows up as No Travel


def test_heatmap_rejects_bad_bbox():
    assert Client().get("/api/heatmap", {"bbox": "1,2,3"}).status_code == 400


def test_storm_scenario_adds_risk():
    data = post({**BASE, "load_lb": 10000, "scenario": "storm"}).json()
    assert data["storm"] is not None
    assert any(r["summary"]["max_risk"] != "Low" for r in data["routes"])
