from datetime import date

import pytest

from app.config import BALANCED_KM_PENALTY, RESULT_LIMIT
from app.scoring import (
    Candidate,
    apply_filters,
    attach_distances,
    balanced_score,
    distance_between,
    haversine_km,
    rank_candidates,
    sort_candidates,
)


def make(
    venue_id: int,
    amount: float,
    distance_km: float | None,
    rating: int | None = None,
) -> Candidate:
    return Candidate(
        venue_id=venue_id,
        venue_name=f"Venue {venue_id}",
        area="Area",
        latitude=None,
        longitude=None,
        amount=amount,
        last_visit=date(2026, 11, 1),
        rating=rating,
        distance_km=distance_km,
    )


# ----- Haversine --------------------------------------------------------------

def test_haversine_one_degree_of_longitude_on_equator():
    assert haversine_km(0.0, 0.0, 0.0, 1.0) == pytest.approx(111.195, abs=0.01)


def test_haversine_same_point_is_zero():
    assert haversine_km(12.97, 77.59, 12.97, 77.59) == pytest.approx(0.0, abs=1e-9)


def test_haversine_is_symmetric():
    a = haversine_km(12.97, 77.59, 13.08, 80.27)
    b = haversine_km(13.08, 80.27, 12.97, 77.59)
    assert a == pytest.approx(b)


def test_haversine_chennai_to_bengaluru_is_about_290_km():
    assert haversine_km(13.0827, 80.2707, 12.9716, 77.5946) == pytest.approx(290, abs=5)


def test_distance_unknown_when_home_missing():
    assert distance_between(None, None, 12.9, 77.5) is None


def test_distance_unknown_when_venue_missing():
    assert distance_between(12.9, 77.5, None, None) is None


def test_attach_distances_sets_values_only_where_possible():
    home_lat, home_lon = 0.0, 0.0
    with_coords = Candidate(1, "A", "X", 0.0, 1.0, 100, date(2026, 1, 1), None)
    without_coords = Candidate(2, "B", "X", None, None, 100, date(2026, 1, 1), None)
    attached = attach_distances([with_coords, without_coords], home_lat, home_lon)
    assert attached[0].distance_km == pytest.approx(111.195, abs=0.01)
    assert attached[1].distance_km is None


# ----- Balanced score ----------------------------------------------------------

def test_penalty_constant_is_twenty_rupees_per_km():
    assert BALANCED_KM_PENALTY == 20.0


def test_balanced_score_adds_twenty_per_km():
    assert balanced_score(150, 3.0) == pytest.approx(150 + 20 * 3.0)


def test_balanced_score_unknown_distance_is_none():
    assert balanced_score(150, None) is None


# ----- Sort modes --------------------------------------------------------------

def test_cheapest_sorts_by_amount_then_distance():
    items = [
        make(1, 200, 1.0),
        make(2, 150, 5.0),
        make(3, 150, 2.0),
    ]
    ordered = sort_candidates(items, "cheapest")
    assert [c.venue_id for c in ordered] == [3, 2, 1]


def test_cheapest_puts_unknown_distance_last_among_equal_amounts():
    items = [make(1, 150, None), make(2, 150, 4.0)]
    ordered = sort_candidates(items, "cheapest")
    assert [c.venue_id for c in ordered] == [2, 1]


def test_nearest_sorts_by_distance_then_amount():
    items = [
        make(1, 100, 3.0),
        make(2, 300, 1.0),
        make(3, 120, 1.0),
    ]
    ordered = sort_candidates(items, "nearest")
    assert [c.venue_id for c in ordered] == [3, 2, 1]


def test_nearest_puts_unknown_distance_last():
    items = [make(1, 50, None), make(2, 300, 9.0)]
    ordered = sort_candidates(items, "nearest")
    assert [c.venue_id for c in ordered] == [2, 1]


def test_balanced_sort_uses_score_and_puts_unknown_last():
    items = [
        make(1, 100, 5.0),  # score 200
        make(2, 180, 0.5),  # score 190
        make(3, 50, None),  # unknown
        make(4, 150, 3.0),  # score 210
    ]
    ordered = sort_candidates(items, "balanced")
    assert [c.venue_id for c in ordered] == [2, 1, 4, 3]


def test_unknown_sort_mode_is_rejected():
    with pytest.raises(ValueError):
        sort_candidates([make(1, 10, 1.0)], "fastest")


# ----- Filters -----------------------------------------------------------------

def test_max_amount_filter_removes_expensive_venues():
    items = [make(1, 100, 1.0), make(2, 300, 1.0)]
    kept = apply_filters(items, max_amount=200)
    assert [c.venue_id for c in kept] == [1]


def test_max_distance_filter_removes_far_venues_but_keeps_unknown():
    items = [make(1, 100, 1.0), make(2, 100, 9.0), make(3, 100, None)]
    kept = apply_filters(items, max_distance_km=5)
    assert [c.venue_id for c in kept] == [1, 3]


# ----- Ranking and best pick ---------------------------------------------------

def test_best_pick_is_lowest_balanced_score_and_comes_first():
    items = [
        make(1, 100, 4.0),  # 180
        make(2, 150, 1.0),  # 170  <- best pick
        make(3, 90, 6.0),   # 210
    ]
    result = rank_candidates(items, "cheapest")
    assert result.best_venue_id == 2
    assert result.cards[0].venue_id == 2
    # Best pick first, then the rest in Cheapest order: venue 3 at 90, venue 1 at 100.
    assert [c.venue_id for c in result.cards] == [2, 3, 1]


def test_best_pick_ignores_venues_without_distance():
    items = [make(1, 10, None), make(2, 500, 1.0)]
    result = rank_candidates(items, "cheapest")
    assert result.best_venue_id == 2


def test_no_best_pick_when_no_distances_are_known():
    items = [make(1, 10, None), make(2, 20, None)]
    result = rank_candidates(items, "cheapest")
    assert result.best_venue_id is None
    assert [c.venue_id for c in result.cards] == [1, 2]


def test_results_are_capped_at_limit():
    items = [make(i, 100 + i, float(i)) for i in range(1, 25)]
    result = rank_candidates(items, "nearest")
    assert len(result.cards) == RESULT_LIMIT


def test_empty_input_gives_empty_result():
    result = rank_candidates([], "balanced")
    assert result.best_venue_id is None
    assert result.cards == []
