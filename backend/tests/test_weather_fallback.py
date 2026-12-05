"""MET Norway fallback: parsing into the Open-Meteo-shaped Series, and switching on 429."""

from unittest.mock import patch

import pytest
from django.core.cache import cache

from routing.clients import weather
from routing.clients.http import RateLimited

T0 = "2026-12-05T06:00:00Z"
T0_UNIX = 1796450400


def _step(time, wind_ms, temp_c, mm1=None, mm6=None):
    data = {"instant": {"details": {"wind_speed": wind_ms, "air_temperature": temp_c}}}
    if mm1 is not None:
        data["next_1_hours"] = {"details": {"precipitation_amount": mm1}}
    if mm6 is not None:
        data["next_6_hours"] = {"details": {"precipitation_amount": mm6}}
    return {"time": time, "data": data}


MET = {
    "properties": {
        "timeseries": [
            _step("2026-12-05T06:00:00Z", 10.0, 5.0, mm1=2.54),   # 0.1 in rain in 06-07
            _step("2026-12-05T07:00:00Z", 20.0, -2.0, mm1=2.54),  # 0.1 in water in 07-08 -> 1.0 in snow
            _step("2026-12-05T08:00:00Z", 10.0, 3.0, mm6=6.0),    # 6-hourly block
            _step("2026-12-05T14:00:00Z", 10.0, 3.0),
        ]
    }
}


def test_met_point_matches_open_meteo_conventions():
    with patch("routing.clients.weather.get_json", return_value=MET):
        s = weather._met_point((39.1, -94.6))
    assert s.source == "MET Norway"
    assert s.start == T0_UNIX
    assert s.wind[0] == pytest.approx(10.0 * weather.MS_TO_MPH)
    # wind interpolated hourly across the 6-hour gap
    assert s.wind[2] == pytest.approx(10.0 * weather.MS_TO_MPH)
    assert s.wind[1] == pytest.approx(20.0 * weather.MS_TO_MPH)
    # precipitation at hour H is the total for H-1..H
    assert s.rain[1] == pytest.approx(0.1)
    assert s.snow[1] == 0.0
    assert s.snow[2] == pytest.approx(1.0)  # 10:1 below 0.5 C
    assert s.rain[2] == 0.0
    # 6 mm over 6 h spread as 1 mm/h for hours 09..14
    for h in range(3, 9):
        assert s.rain[h] == pytest.approx(1 / 25.4)
    r = weather.reading_at(s, T0_UNIX + 1.5 * 3600)
    assert r.available and r.snow_in_hr == pytest.approx(1.0)


def test_rate_limit_switches_to_met_and_labels_source():
    cache.clear()
    weather._open_meteo_blocked_until = 0.0
    with patch("routing.clients.weather._fetch_batch", side_effect=RateLimited("429")) as om, patch(
        "routing.clients.weather.get_json", return_value=MET
    ):
        out = weather.series_for([(39.1, -94.6), (39.5, -100.2)])
        assert om.call_count == 1
        assert weather.source_label(out) == "MET Norway"
        # while blocked, Open-Meteo is not called again
        cache.clear()
        weather.series_for([(40.0, -101.0)])
        assert om.call_count == 1
    weather._open_meteo_blocked_until = 0.0
