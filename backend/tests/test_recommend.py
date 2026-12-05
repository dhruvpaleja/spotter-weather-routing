from routing.recommend import RouteSummary, recommend, summarize
from routing.risk import Risk


def make(route_id, *, nt=0.0, severe=0.0, high=0.0, moderate=0.0, low=100.0, hours=10.0):
    miles = {Risk.NO_TRAVEL: nt, Risk.SEVERE: severe, Risk.HIGH: high, Risk.MODERATE: moderate, Risk.LOW: low}
    total = sum(miles.values())
    avg = sum(int(k) * v for k, v in miles.items()) / total
    max_risk = max((k for k, v in miles.items() if v > 0), default=Risk.LOW)
    return RouteSummary(route_id, f"Route {route_id}", total, hours, miles, avg, max_risk)


def test_fewest_severe_miles_wins_even_if_slower():
    rec = recommend([make("A", severe=20, hours=8), make("B", severe=5, hours=12)])
    assert rec.route_id == "B"
    assert "20 mi of Severe" in rec.explanation


def test_no_travel_is_worse_than_any_amount_of_severe():
    rec = recommend([make("A", nt=1), make("B", severe=200)])
    assert rec.route_id == "B"
    assert "No Travel" in rec.explanation


def test_high_miles_break_a_severe_tie():
    rec = recommend([make("A", severe=10, high=40), make("B", severe=10, high=15)])
    assert rec.route_id == "B"
    assert "High risk" in rec.explanation


def test_average_score_breaks_a_high_tie():
    rec = recommend([make("A", high=10, moderate=50, low=50), make("B", high=10, moderate=5, low=95)])
    assert rec.route_id == "B"
    assert "average risk" in rec.explanation


def test_travel_time_is_the_last_tie_break():
    rec = recommend([make("A", hours=11), make("B", hours=9.5)])
    assert rec.route_id == "B"
    assert "faster route wins by 1 h 30 min" in rec.explanation


def test_ranking_order_is_complete():
    rec = recommend([make("A", severe=1), make("B", nt=2), make("C")])
    assert rec.ranking == ["C", "A", "B"]


def test_float_noise_does_not_decide():
    a = make("A", severe=10.00001, hours=9)
    b = make("B", severe=10.0, hours=10)
    assert recommend([a, b]).route_id == "A"


def test_warning_when_every_route_has_no_travel():
    rec = recommend([make("A", nt=5), make("B", nt=9)])
    assert rec.route_id == "A"
    assert any("Delay departure" in w for w in rec.warnings)


def test_warning_when_best_route_still_has_severe():
    rec = recommend([make("A", severe=5)])
    assert rec.warnings and "Severe" in rec.warnings[0]


def test_no_routes():
    assert recommend([]).route_id is None


def test_summarize_weights_by_miles():
    s = summarize("A", "Route A", 100, 2, [Risk.LOW, Risk.SEVERE, Risk.LOW], [25, 50, 25])
    assert s.severe_miles == 50
    assert s.avg_risk_score == 1.5
    assert s.max_risk == Risk.SEVERE
