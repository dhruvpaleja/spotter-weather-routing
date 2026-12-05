"""Route summaries and the recommendation. Pure functions.

Ranking, best first:
  1. fewest No Travel miles (any No Travel also flags the route as unsafe)
  2. fewest Severe miles
  3. fewest High miles
  4. lowest mile-weighted average risk score (Low=0 ... No Travel=4)
  5. shortest travel time

Miles are compared at 0.1 mile and scores at 0.01 so float noise from
sampling never decides a tie on its own.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .risk import RISK_LABELS, Risk


@dataclass
class RouteSummary:
    route_id: str
    label: str
    distance_mi: float
    duration_h: float
    miles_by_risk: dict[Risk, float]
    avg_risk_score: float
    max_risk: Risk
    worst_stretch: str | None = None  # e.g. "Severe wind near mile 212"

    @property
    def no_travel_miles(self) -> float:
        return self.miles_by_risk.get(Risk.NO_TRAVEL, 0.0)

    @property
    def severe_miles(self) -> float:
        return self.miles_by_risk.get(Risk.SEVERE, 0.0)

    @property
    def high_miles(self) -> float:
        return self.miles_by_risk.get(Risk.HIGH, 0.0)

    @property
    def has_no_travel(self) -> bool:
        return self.no_travel_miles > 0


def summarize(
    route_id: str,
    label: str,
    distance_mi: float,
    duration_h: float,
    checkpoint_risks: list[Risk],
    checkpoint_miles: list[float],
) -> RouteSummary:
    miles = {level: 0.0 for level in Risk}
    for risk, mi in zip(checkpoint_risks, checkpoint_miles):
        miles[risk] += mi
    covered = sum(checkpoint_miles) or 1.0
    avg = sum(int(r) * mi for r, mi in zip(checkpoint_risks, checkpoint_miles)) / covered
    return RouteSummary(
        route_id=route_id,
        label=label,
        distance_mi=distance_mi,
        duration_h=duration_h,
        miles_by_risk=miles,
        avg_risk_score=avg,
        max_risk=max(checkpoint_risks, default=Risk.LOW),
    )


CRITERIA = ("no_travel", "severe", "high", "avg", "time")


def rank_key(s: RouteSummary) -> tuple:
    return (
        round(s.no_travel_miles, 1),
        round(s.severe_miles, 1),
        round(s.high_miles, 1),
        round(s.avg_risk_score, 2),
        round(s.duration_h, 3),
    )


@dataclass
class Recommendation:
    route_id: str | None
    ranking: list[str]
    explanation: str
    warnings: list[str] = field(default_factory=list)


def _deciding_criterion(a: RouteSummary, b: RouteSummary) -> str | None:
    for name, x, y in zip(CRITERIA, rank_key(a), rank_key(b)):
        if x != y:
            return name
    return None


def _mi(x: float) -> str:
    if x <= 0:
        return "none"
    return f"{x:.0f} mi" if x >= 1 else f"{x:.1f} mi"


def _hours(h: float) -> str:
    total = round(h * 60)
    return f"{total // 60} h {total % 60:02d} min"


def _compare_sentence(best: RouteSummary, other: RouteSummary) -> str:
    why = _deciding_criterion(best, other)
    if why == "no_travel":
        return (
            f"{other.label} runs into {_mi(other.no_travel_miles)} of No Travel conditions"
            + (f" against {_mi(best.no_travel_miles)} on {best.label}." if best.has_no_travel else f"; {best.label} has none.")
        )
    if why == "severe":
        return f"{other.label} has {_mi(other.severe_miles)} of Severe weather; {best.label} has {_mi(best.severe_miles)}."
    if why == "high":
        return (
            f"Severe mileage ties with {other.label}, but {other.label} has {_mi(other.high_miles)} of High risk "
            f"and {best.label} has {_mi(best.high_miles)}."
        )
    if why == "avg":
        return (
            f"Severe and High mileage tie with {other.label}, but {best.label} sees milder weather overall "
            f"(average risk {best.avg_risk_score:.2f} vs {other.avg_risk_score:.2f})."
        )
    if why == "time":
        diff = other.duration_h - best.duration_h
        return f"Weather risk is the same as {other.label}, so the faster route wins by {_hours(diff)}."
    return f"{other.label} is identical on every criterion; {best.label} is listed first."


def recommend(summaries: list[RouteSummary]) -> Recommendation:
    if not summaries:
        return Recommendation(route_id=None, ranking=[], explanation="No routes to compare.")

    ordered = sorted(summaries, key=rank_key)
    best = ordered[0]
    warnings: list[str] = []

    if len(ordered) == 1:
        lead = f"{best.label} is the only route available."
    else:
        lead = f"{best.label} is recommended."
    parts = [lead]

    if best.max_risk <= Risk.MODERATE:
        parts.append(f"Its worst conditions are {best.max_risk.label}.")
    for other in ordered[1:]:
        parts.append(_compare_sentence(best, other))

    if best.has_no_travel:
        warnings.append(
            "Every route crosses No Travel conditions at the planned departure time. "
            "Delay departure or wait out the weather before driving."
        )
    elif best.severe_miles > 0:
        warnings.append(
            f"Even the recommended route has {_mi(best.severe_miles)} of Severe weather. "
            "Consider a later departure."
        )

    return Recommendation(
        route_id=best.route_id,
        ranking=[s.route_id for s in ordered],
        explanation=" ".join(parts),
        warnings=warnings,
    )


def miles_by_label(s: RouteSummary) -> dict[str, float]:
    return {RISK_LABELS[level]: round(mi, 1) for level, mi in s.miles_by_risk.items()}
