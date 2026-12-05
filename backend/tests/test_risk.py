import pytest

from routing.risk import (
    Risk,
    assess,
    load_adjusted_wind_risk,
    rain_index,
    rain_risk,
    risk_index,
    snow_index,
    snow_risk,
    wind_index,
    wind_risk,
)

L, M, H, S, N = Risk.LOW, Risk.MODERATE, Risk.HIGH, Risk.SEVERE, Risk.NO_TRAVEL


@pytest.mark.parametrize(
    "mph,expected",
    [(0, L), (24.9, L), (25, M), (34.9, M), (35, H), (44.9, H), (45, S), (54.9, S), (55, N), (90, N)],
)
def test_wind_bands(mph, expected):
    assert wind_risk(mph) == expected


@pytest.mark.parametrize(
    "rate,expected",
    [(0, L), (0.099, L), (0.10, M), (0.249, M), (0.25, H), (0.499, H), (0.50, S), (1.00, S), (1.001, N), (2.5, N)],
)
def test_rain_bands(rate, expected):
    assert rain_risk(rate) == expected


@pytest.mark.parametrize(
    "rate,expected",
    [(0, L), (0.49, L), (0.5, M), (0.99, M), (1.0, H), (1.99, H), (2.0, S), (3.0, S), (3.01, N), (6, N)],
)
def test_snow_bands(rate, expected):
    assert snow_risk(rate) == expected


class TestLoadRules:
    @pytest.mark.parametrize("load", [0, 10_000, 30_000, 45_000, 80_000])
    def test_55_mph_is_no_travel_for_any_load(self, load):
        assert load_adjusted_wind_risk(55, load)[0] == N

    def test_45_to_54_mph_with_more_than_30k_is_no_travel(self):
        assert load_adjusted_wind_risk(45, 30_001)[0] == N
        assert load_adjusted_wind_risk(54.9, 35_000)[0] == N

    def test_45_to_54_mph_at_exactly_30k_stays_severe(self):
        assert load_adjusted_wind_risk(50, 30_000)[0] == S

    def test_35_to_44_mph_with_more_than_40k_is_severe(self):
        assert load_adjusted_wind_risk(35, 40_001)[0] == S
        assert load_adjusted_wind_risk(44.9, 80_000)[0] == S

    def test_35_to_44_mph_at_exactly_40k_stays_high(self):
        assert load_adjusted_wind_risk(40, 40_000)[0] == H

    def test_35_to_44_mph_between_30k_and_40k_stays_high(self):
        assert load_adjusted_wind_risk(40, 35_000)[0] == H

    def test_load_does_not_change_light_wind(self):
        assert load_adjusted_wind_risk(34.9, 80_000)[0] == M
        assert load_adjusted_wind_risk(10, 80_000)[0] == L

    def test_load_rule_gives_a_reason(self):
        risk, reason = load_adjusted_wind_risk(47, 35_000)
        assert risk == N and "35,000 lb" in reason and "30,000" in reason


class TestAssess:
    def test_worst_factor_wins(self):
        a = assess(wind_mph=10, rain_in_hr=0.3, snow_in_hr=0.6, load_lb=0)
        assert (a.wind, a.rain, a.snow, a.risk) == (L, H, M, H)
        assert a.reasons == ["Rain 0.30 in/hr is High"]

    def test_ties_list_every_factor(self):
        a = assess(wind_mph=36, rain_in_hr=0.3, snow_in_hr=0, load_lb=0)
        assert a.risk == H and len(a.reasons) == 2

    def test_load_rule_beats_precip(self):
        a = assess(wind_mph=46, rain_in_hr=0.6, snow_in_hr=0, load_lb=36_000)
        assert a.risk == N
        assert "36,000 lb" in a.reasons[0]

    def test_calm_is_low(self):
        a = assess(5, 0, 0, 20_000)
        assert a.risk == L and a.score == 0
        assert a.reasons == ["All factors below Moderate thresholds"]


class TestHeatmapIndex:
    @pytest.mark.parametrize("mph", [0, 12, 24.9, 25, 30, 35, 44, 45, 54.9, 55, 70])
    def test_floor_of_wind_index_is_the_level(self, mph):
        assert int(wind_index(mph)) == wind_risk(mph)

    @pytest.mark.parametrize("rate", [0, 0.05, 0.1, 0.25, 0.4, 0.5, 1.0, 1.2])
    def test_floor_of_rain_index_is_the_level(self, rate):
        assert int(rain_index(rate)) == rain_risk(rate)

    @pytest.mark.parametrize("rate", [0, 0.3, 0.5, 1.0, 2.0, 3.0, 3.5])
    def test_floor_of_snow_index_is_the_level(self, rate):
        assert int(snow_index(rate)) == snow_risk(rate)

    def test_index_rises_within_a_band(self):
        assert wind_index(26) < wind_index(30) < wind_index(34)

    def test_load_rule_shows_in_index(self):
        assert int(wind_index(47, 35_000)) == N
        assert int(wind_index(40, 45_000)) == S

    def test_combined_index_takes_the_worst(self):
        assert risk_index(10, 0, 2.5, 0) == snow_index(2.5)
