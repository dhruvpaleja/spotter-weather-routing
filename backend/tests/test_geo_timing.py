import pytest

from routing import geo
from routing.timing import HOUR, elapsed_with_hos, truck_segment_durations


def test_haversine_known_distance():
    dallas, denver = (-96.797, 32.7767), (-104.9903, 39.7392)
    assert geo.haversine_mi(dallas, denver) == pytest.approx(663, abs=5)


def test_sample_distances_include_both_ends():
    assert geo.sample_distances(60, 25) == [0, 25, 50, 60]
    assert geo.sample_distances(50, 25) == [0, 25, 50]


def test_coverage_sums_to_route_length():
    marks = geo.sample_distances(137, 25)
    cov = geo.coverage_miles(marks)
    assert sum(cov) == pytest.approx(137)
    assert cov[0] == 12.5 and cov[1] == 25


def test_interpolate_midpoint():
    coords = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0)]
    cum = [0.0, 10.0, 20.0]
    point, i, f = geo.interpolate(coords, cum, 15)
    assert point == pytest.approx((1.0, 0.5)) and i == 1 and f == pytest.approx(0.5)


def test_overlap_of_identical_and_distant_lines():
    a = [(-100 + i * 0.01, 40.0) for i in range(100)]
    b = [(-100 + i * 0.01, 41.0) for i in range(100)]
    assert geo.overlap_fraction(a, a) == 1.0
    assert geo.overlap_fraction(a, b) == 0.0


def test_offset_point_goes_left_of_travel():
    # travelling north, left is west
    lon, lat = geo.offset_point((-100, 30), (-100, 40), 0.2)
    assert lon < -100 and lat == pytest.approx(35)


def test_truck_speed_cap():
    # 1609.344 m in 40 s is 90 mph; capped to 65 mph
    assert truck_segment_durations([1609.344], [40])[0] == pytest.approx(3600 / 65)
    assert truck_segment_durations([1609.344], [120])[0] == 120  # slower than cap: unchanged


@pytest.mark.parametrize(
    "drive_h,elapsed_h",
    [
        (0, 0),
        (8, 8),  # break is due after 8 h, not at 8 h
        (9, 9.5),
        (11, 11.5),
        (12, 12 + 0.5 + 10),  # one full shift done
        (22, 22 + 0.5 + 10 + 0.5),  # end of second shift
        (23, 23 + 2 * (0.5 + 10)),
    ],
)
def test_hours_of_service(drive_h, elapsed_h):
    assert elapsed_with_hos(drive_h * HOUR) == pytest.approx(elapsed_h * HOUR)
