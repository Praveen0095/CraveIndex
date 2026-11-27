"""Pure scoring logic for the dish finder. No database access here."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import date
from math import asin, cos, radians, sin, sqrt

from app.config import BALANCED_KM_PENALTY, RESULT_LIMIT

EARTH_RADIUS_KM = 6371.0088
SORT_MODES = ("cheapest", "nearest", "balanced")


@dataclass(frozen=True)
class Candidate:
    venue_id: int
    venue_name: str
    area: str
    latitude: float | None
    longitude: float | None
    amount: float
    last_visit: date
    rating: int | None
    distance_km: float | None = None


@dataclass(frozen=True)
class RankedResult:
    sort: str
    best_venue_id: int | None
    # Best pick first when one exists, then the rest in sort order. Capped at RESULT_LIMIT.
    cards: list[Candidate]


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometers between two points given in degrees."""
    phi1, phi2 = radians(lat1), radians(lat2)
    d_phi = radians(lat2 - lat1)
    d_lambda = radians(lon2 - lon1)
    a = sin(d_phi / 2) ** 2 + cos(phi1) * cos(phi2) * sin(d_lambda / 2) ** 2
    a = min(1.0, max(0.0, a))
    return 2 * EARTH_RADIUS_KM * asin(sqrt(a))


def distance_between(
    home_latitude: float | None,
    home_longitude: float | None,
    latitude: float | None,
    longitude: float | None,
) -> float | None:
    """Distance from home to a venue, or None when either point lacks coordinates."""
    if None in (home_latitude, home_longitude, latitude, longitude):
        return None
    return haversine_km(home_latitude, home_longitude, latitude, longitude)


def attach_distances(
    candidates: list[Candidate],
    home_latitude: float | None,
    home_longitude: float | None,
) -> list[Candidate]:
    return [
        replace(
            candidate,
            distance_km=distance_between(
                home_latitude, home_longitude, candidate.latitude, candidate.longitude
            ),
        )
        for candidate in candidates
    ]


def balanced_score(amount: float, distance_km: float | None) -> float | None:
    """Amount plus a per kilometer penalty. None when the distance is unknown."""
    if distance_km is None:
        return None
    return amount + BALANCED_KM_PENALTY * distance_km


def apply_filters(
    candidates: list[Candidate],
    max_amount: float | None = None,
    max_distance_km: float | None = None,
) -> list[Candidate]:
    """Drop venues above the amount cap or beyond the distance cap.

    Venues with unknown distance are kept by the distance filter.
    """
    kept: list[Candidate] = []
    for candidate in candidates:
        if max_amount is not None and candidate.amount > max_amount:
            continue
        if (
            max_distance_km is not None
            and candidate.distance_km is not None
            and candidate.distance_km > max_distance_km
        ):
            continue
        kept.append(candidate)
    return kept


def _sort_key(mode: str):
    if mode == "cheapest":
        # Amount ascending, then distance ascending; unknown distance last.
        return lambda c: (
            c.amount,
            c.distance_km is None,
            c.distance_km if c.distance_km is not None else 0.0,
            c.venue_id,
        )
    if mode == "nearest":
        # Distance ascending with unknown last, then amount ascending.
        return lambda c: (
            c.distance_km is None,
            c.distance_km if c.distance_km is not None else 0.0,
            c.amount,
            c.venue_id,
        )
    if mode == "balanced":
        # Balanced score ascending; venues without a distance go after all scored venues.
        def key(c: Candidate):
            score = balanced_score(c.amount, c.distance_km)
            return (
                score is None,
                score if score is not None else 0.0,
                c.amount,
                c.venue_id,
            )

        return key
    raise ValueError(f"Unknown sort mode: {mode}")


def sort_candidates(candidates: list[Candidate], mode: str) -> list[Candidate]:
    return sorted(candidates, key=_sort_key(mode))


def rank_candidates(
    candidates: list[Candidate], mode: str, limit: int = RESULT_LIMIT
) -> RankedResult:
    """Pick the best pick by lowest balanced score, then order the rest by mode."""
    if mode not in SORT_MODES:
        raise ValueError(f"Unknown sort mode: {mode}")

    scored = [c for c in candidates if c.distance_km is not None]
    best: Candidate | None = None
    if scored:
        best = min(
            scored,
            key=lambda c: (
                balanced_score(c.amount, c.distance_km),
                c.amount,
                c.venue_id,
            ),
        )

    rest = [c for c in candidates if best is None or c.venue_id != best.venue_id]
    ordered = ([best] if best is not None else []) + sort_candidates(rest, mode)
    return RankedResult(
        sort=mode,
        best_venue_id=best.venue_id if best is not None else None,
        cards=ordered[:limit],
    )
