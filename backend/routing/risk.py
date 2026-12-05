"""Weather risk rules for a loaded truck.

Pure functions only: no I/O, no Django. Everything here is covered by
tests/test_risk.py, including each threshold boundary.

Boundary convention: the brief's bands overlap at their edges
("0.10-0.25 Moderate", "0.25-0.50 High"). A value sitting exactly on a
shared edge goes to the higher band, except the top edge of Severe for
rain/snow, where the brief says "> 1.00" / "> 3.0" is No Travel, so 1.00
and 3.0 themselves stay Severe. Wind bands are written as whole mph
ranges (25-34, 35-44, ...) so wind uses half-open intervals: 34.9 is
Moderate, 35.0 is High.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum


class Risk(IntEnum):
    LOW = 0
    MODERATE = 1
    HIGH = 2
    SEVERE = 3
    NO_TRAVEL = 4

    @property
    def label(self) -> str:
        return RISK_LABELS[self]


RISK_LABELS = {
    Risk.LOW: "Low",
    Risk.MODERATE: "Moderate",
    Risk.HIGH: "High",
    Risk.SEVERE: "Severe",
    Risk.NO_TRAVEL: "No Travel",
}

# Lower edges of Moderate, High, Severe and No Travel.
WIND_EDGES_MPH = (25.0, 35.0, 45.0, 55.0)
RAIN_EDGES_IN_HR = (0.10, 0.25, 0.50, 1.00)
SNOW_EDGES_IN_HR = (0.5, 1.0, 2.0, 3.0)

HEAVY_LOAD_LB = 30_000  # above this, 45-54 mph wind is No Travel
VERY_HEAVY_LOAD_LB = 40_000  # above this, 35-44 mph wind is Severe


def wind_risk(mph: float) -> Risk:
    if mph >= WIND_EDGES_MPH[3]:
        return Risk.NO_TRAVEL
    if mph >= WIND_EDGES_MPH[2]:
        return Risk.SEVERE
    if mph >= WIND_EDGES_MPH[1]:
        return Risk.HIGH
    if mph >= WIND_EDGES_MPH[0]:
        return Risk.MODERATE
    return Risk.LOW


def _precip_risk(rate: float, edges: tuple[float, float, float, float]) -> Risk:
    moderate, high, severe, no_travel = edges
    if rate > no_travel:
        return Risk.NO_TRAVEL
    if rate >= severe:
        return Risk.SEVERE
    if rate >= high:
        return Risk.HIGH
    if rate >= moderate:
        return Risk.MODERATE
    return Risk.LOW


def rain_risk(in_per_hr: float) -> Risk:
    return _precip_risk(in_per_hr, RAIN_EDGES_IN_HR)


def snow_risk(in_per_hr: float) -> Risk:
    return _precip_risk(in_per_hr, SNOW_EDGES_IN_HR)


def load_adjusted_wind_risk(mph: float, load_lb: float) -> tuple[Risk, str | None]:
    """Wind risk after the load rules. Returns (risk, reason-if-a-load-rule-fired)."""
    base = wind_risk(mph)
    if mph >= WIND_EDGES_MPH[3]:
        return Risk.NO_TRAVEL, None  # No Travel for any load; base rule already says so
    if mph >= WIND_EDGES_MPH[2] and load_lb > HEAVY_LOAD_LB:
        return Risk.NO_TRAVEL, (
            f"Wind {mph:.0f} mph with a {load_lb:,.0f} lb load "
            f"(over {HEAVY_LOAD_LB:,} lb) is No Travel"
        )
    if mph >= WIND_EDGES_MPH[1] and load_lb > VERY_HEAVY_LOAD_LB:
        return Risk.SEVERE, (
            f"Wind {mph:.0f} mph with a {load_lb:,.0f} lb load "
            f"(over {VERY_HEAVY_LOAD_LB:,} lb) is Severe"
        )
    return base, None


@dataclass(frozen=True)
class Assessment:
    risk: Risk
    wind: Risk
    rain: Risk
    snow: Risk
    reasons: list[str] = field(default_factory=list)

    @property
    def score(self) -> int:
        return int(self.risk)


def assess(wind_mph: float, rain_in_hr: float, snow_in_hr: float, load_lb: float) -> Assessment:
    """Checkpoint risk = worst of wind (after load rules), rain and snow."""
    wind, load_reason = load_adjusted_wind_risk(wind_mph, load_lb)
    rain = rain_risk(rain_in_hr)
    snow = snow_risk(snow_in_hr)
    overall = max(wind, rain, snow)

    reasons: list[str] = []
    if overall == Risk.LOW:
        reasons.append("All factors below Moderate thresholds")
    else:
        # Name every factor that reaches the overall level, worst first.
        if wind == overall:
            reasons.append(load_reason or f"Wind {wind_mph:.0f} mph is {wind.label}")
        if rain == overall:
            reasons.append(f"Rain {rain_in_hr:.2f} in/hr is {rain.label}")
        if snow == overall:
            reasons.append(f"Snow {snow_in_hr:.2f} in/hr is {snow.label}")
    return Assessment(risk=overall, wind=wind, rain=rain, snow=snow, reasons=reasons)


# --- Continuous index for the heatmap --------------------------------------
#
# The heatmap needs a smooth value rather than five steps. risk_index maps a
# reading onto [0, 4] so that floor(index) is always the discrete level, and
# the fractional part says how far into the band the reading is.


def _fraction_in_band(value: float, level: Risk, edges: tuple[float, float, float, float]) -> float:
    if level == Risk.NO_TRAVEL:
        return 0.0
    lo = 0.0 if level == Risk.LOW else edges[level - 1]
    hi = edges[level]
    return min(max((value - lo) / (hi - lo), 0.0), 0.999)


def _index(level: Risk, fraction: float) -> float:
    return 4.0 if level == Risk.NO_TRAVEL else level + fraction


def wind_index(mph: float, load_lb: float = 0) -> float:
    adjusted, _ = load_adjusted_wind_risk(mph, load_lb)
    return _index(adjusted, _fraction_in_band(mph, wind_risk(mph), WIND_EDGES_MPH))


def rain_index(in_per_hr: float) -> float:
    level = rain_risk(in_per_hr)
    return _index(level, _fraction_in_band(in_per_hr, level, RAIN_EDGES_IN_HR))


def snow_index(in_per_hr: float) -> float:
    level = snow_risk(in_per_hr)
    return _index(level, _fraction_in_band(in_per_hr, level, SNOW_EDGES_IN_HR))


def risk_index(wind_mph: float, rain_in_hr: float, snow_in_hr: float, load_lb: float) -> float:
    return max(wind_index(wind_mph, load_lb), rain_index(rain_in_hr), snow_index(snow_in_hr))
