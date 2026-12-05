"""Turning road segments into truck ETAs. Pure functions."""

from __future__ import annotations

from .geo import METERS_PER_MILE

HOUR = 3600.0
TRUCK_SPEED_CAP_MPH = 65.0

# Simplified FMCSA hours-of-service for property carriers.
HOS_DRIVE_LIMIT_S = 11 * HOUR  # max driving per shift
HOS_BREAK_AFTER_S = 8 * HOUR  # 30-minute break due after 8 h of driving
HOS_BREAK_S = 0.5 * HOUR
HOS_REST_S = 10 * HOUR  # off duty before the next shift


def truck_segment_durations(
    distances_m: list[float], durations_s: list[float], cap_mph: float = TRUCK_SPEED_CAP_MPH
) -> list[float]:
    """OSRM's car profile is too quick for a loaded truck on open highway.
    Keep OSRM's time where it is slower than the cap, otherwise use the cap."""
    cap_mps = cap_mph * METERS_PER_MILE / HOUR
    return [max(t, d / cap_mps) for d, t in zip(distances_m, durations_s)]


def elapsed_with_hos(drive_s: float) -> float:
    """Wall-clock time needed to accumulate `drive_s` seconds of driving.

    Adds a 30-minute break once a shift passes 8 h of driving and a 10-hour
    rest after every 11 h of driving. The 14-hour window and the 70-hour/
    8-day limit are not modelled.
    """
    if drive_s <= 0:
        return 0.0
    finished_shifts = int((drive_s - 1e-9) // HOS_DRIVE_LIMIT_S)
    into_shift = drive_s - finished_shifts * HOS_DRIVE_LIMIT_S
    elapsed = drive_s + finished_shifts * (HOS_REST_S + HOS_BREAK_S)
    if into_shift > HOS_BREAK_AFTER_S:
        elapsed += HOS_BREAK_S
    return elapsed
