from datetime import date, timedelta

import pytest
from sqlalchemy import select

from app import services
from app.models import Dish, Entry, PendingEntry, Profile, Venue
from app.services import InputError
from app.timeutil import today_local


def meal(**overrides):
    values = {
        "venue_name": "Sample Biryani House",
        "area": "Old Town",
        "dish_name": "Chicken Biryani",
        "amount": 180,
        "meal_date": today_local() - timedelta(days=1),
        "rating": 4,
        "note": "Extra raita",
        "latitude": None,
        "longitude": None,
    }
    values.update(overrides)
    return services.build_meal_input(**values)


# ----- Validation --------------------------------------------------------------

def test_amount_must_be_positive():
    with pytest.raises(InputError):
        meal(amount=0)


def test_amount_must_not_exceed_limit():
    with pytest.raises(InputError):
        meal(amount=100001)


def test_amount_at_limit_is_accepted():
    assert meal(amount=100000).amount == 100000


def test_meal_date_cannot_be_in_future():
    with pytest.raises(InputError):
        meal(meal_date=today_local() + timedelta(days=1))


def test_meal_date_today_is_accepted():
    assert meal(meal_date=today_local()).meal_date == today_local()


def test_meal_date_accepts_iso_string():
    yesterday = today_local() - timedelta(days=1)
    assert meal(meal_date=yesterday.isoformat()).meal_date == yesterday


def test_meal_date_rejects_bad_format():
    with pytest.raises(InputError):
        meal(meal_date="27/11/2026")


@pytest.mark.parametrize("rating", [0, 6, -1])
def test_rating_out_of_range_is_rejected(rating):
    with pytest.raises(InputError):
        meal(rating=rating)


def test_rating_blank_becomes_none():
    assert meal(rating="").rating is None


def test_text_is_trimmed_and_length_limited():
    assert meal(venue_name="   Spice Lane  ").venue_name == "Spice Lane"
    with pytest.raises(InputError):
        meal(note="x" * 201)


def test_required_text_cannot_be_blank():
    with pytest.raises(InputError):
        meal(venue_name="   ")


def test_coordinates_must_come_in_pairs():
    with pytest.raises(InputError):
        meal(latitude=12.9)


def test_latitude_range_is_checked():
    with pytest.raises(InputError):
        meal(latitude=91, longitude=10)


def test_non_numeric_amount_is_rejected():
    with pytest.raises(InputError):
        meal(amount="lots")


# ----- Saving and matching -----------------------------------------------------

def test_record_meal_creates_venue_dish_and_entry(session):
    entry = services.record_meal(session, meal())
    assert entry.id is not None
    assert entry.dish.name == "chicken biryani"
    assert entry.venue.name == "Sample Biryani House"
    assert session.scalar(select(Venue).where(Venue.name_key == "sample biryani house")) is not None


def test_venue_matching_ignores_case_and_extra_spaces(session):
    services.record_meal(session, meal(venue_name="Dum   Corner", area="Old  Town"))
    services.record_meal(session, meal(venue_name="dum corner", area="old town"))
    venues = session.scalars(select(Venue)).all()
    assert len(venues) == 1


def test_same_name_in_different_area_is_a_different_venue(session):
    services.record_meal(session, meal(area="Old Town"))
    services.record_meal(session, meal(area="Ring Road"))
    assert len(session.scalars(select(Venue)).all()) == 2


def test_dish_names_are_stored_lowercase(session):
    services.record_meal(session, meal(dish_name="  MUTTON   Biryani "))
    names = [d.name for d in session.scalars(select(Dish)).all()]
    assert names == ["mutton biryani"]


def test_new_coordinates_update_existing_venue(session):
    services.record_meal(session, meal(latitude=12.9, longitude=77.5))
    services.record_meal(session, meal(latitude=12.95, longitude=77.6))
    venue = session.scalar(select(Venue))
    assert (venue.latitude, venue.longitude) == (12.95, 77.6)


def test_missing_coordinates_keep_existing_venue_coordinates(session):
    services.record_meal(session, meal(latitude=12.9, longitude=77.5))
    services.record_meal(session, meal())
    venue = session.scalar(select(Venue))
    assert (venue.latitude, venue.longitude) == (12.9, 77.5)


# ----- Pending to saved flow ---------------------------------------------------

def test_queue_meal_creates_pending_only(session):
    pending = services.queue_meal(session, meal(latitude=12.9, longitude=77.5))
    assert pending.id is not None
    assert pending.dish_name == "chicken biryani"
    assert session.scalars(select(Entry)).all() == []
    assert session.scalars(select(Venue)).all() == []


def test_approve_pending_converts_to_records_and_removes_pending(session):
    pending = services.queue_meal(session, meal())
    pending_id = pending.id

    entry = services.approve_pending(session, pending_id)

    assert session.get(PendingEntry, pending_id) is None
    assert entry.venue.name == "Sample Biryani House"
    assert entry.dish.name == "chicken biryani"
    assert entry.amount == 180
    assert len(session.scalars(select(Entry)).all()) == 1


def test_approve_uses_review_coordinates_when_given(session):
    pending = services.queue_meal(session, meal())
    services.approve_pending(session, pending.id, latitude="12.97", longitude="77.59")
    venue = session.scalar(select(Venue))
    assert (venue.latitude, venue.longitude) == (12.97, 77.59)


def test_approve_keeps_pending_coordinates_when_review_fields_blank(session):
    pending = services.queue_meal(session, meal(latitude=12.9, longitude=77.5))
    services.approve_pending(session, pending.id, latitude="", longitude="")
    venue = session.scalar(select(Venue))
    assert (venue.latitude, venue.longitude) == (12.9, 77.5)


def test_approve_missing_pending_raises(session):
    with pytest.raises(InputError):
        services.approve_pending(session, 999)


def test_discard_pending_removes_row_without_creating_records(session):  # noqa: D103
    pending = services.queue_meal(session, meal())
    assert services.discard_pending(session, pending.id) is True
    assert session.scalars(select(PendingEntry)).all() == []
    assert session.scalars(select(Entry)).all() == []


def test_discard_missing_pending_returns_false(session):
    assert services.discard_pending(session, 999) is False


# ----- Profile -----------------------------------------------------------------

def test_profile_is_created_on_first_read(session):
    profile = services.get_profile(session)
    assert profile.id == 1
    assert profile.home_latitude is None


def test_update_profile_saves_home_details(session):
    services.update_profile(session, "Sample area", "12.97", "77.59")
    profile = session.get(Profile, 1)
    assert profile.home_area == "Sample area"
    assert (profile.home_latitude, profile.home_longitude) == (12.97, 77.59)


def test_update_profile_can_require_area(session):
    with pytest.raises(InputError):
        services.update_profile(session, "  ", require_area=True)


# ----- Places listing ----------------------------------------------------------

def test_list_places_groups_by_area_with_price_range_and_last_visit(session):
    today = today_local()
    services.record_meal(session, meal(amount=150, meal_date=today - timedelta(days=5)))
    services.record_meal(session, meal(amount=220, meal_date=today - timedelta(days=1)))
    services.record_meal(session, meal(venue_name="Spice Lane", area="Indiranagar", amount=90))

    groups = services.list_places(session)
    assert [g["area"] for g in groups] == ["Indiranagar", "Old Town"]

    old_town = groups[1]["venues"][0]
    dish = old_town["dishes"][0]
    assert dish["name"] == "chicken biryani"
    assert dish["lowest_amount"] == 150
    assert dish["highest_amount"] == 220
    assert dish["last_visit"] == today - timedelta(days=1)


def test_list_places_can_filter_by_area(session):
    services.record_meal(session, meal())
    services.record_meal(session, meal(venue_name="Spice Lane", area="Indiranagar"))
    groups = services.list_places(session, "old town")
    assert [g["area"] for g in groups] == ["Old Town"]


# ----- Dish finder data path ----------------------------------------------------

def test_find_dish_uses_latest_entry_per_venue(session):
    today = today_local()
    services.record_meal(session, meal(amount=300, meal_date=today - timedelta(days=30)))
    services.record_meal(session, meal(amount=200, meal_date=today - timedelta(days=2)))
    result = services.find_dish(session, "chicken biryani")
    assert len(result.cards) == 1
    assert result.cards[0].amount == 200


def test_find_dish_filters_on_latest_amount(session):
    services.record_meal(session, meal(amount=300))
    services.record_meal(session, meal(venue_name="Dum Corner", area="Old Town", amount=120))
    result = services.find_dish(session, "chicken biryani", max_amount=200)
    assert [c.venue_name for c in result.cards] == ["Dum Corner"]


def test_find_dish_rejects_bad_sort(session):
    with pytest.raises(InputError):
        services.find_dish(session, "chicken biryani", sort="fastest")


def test_find_dish_rejects_negative_distance(session):
    with pytest.raises(InputError):
        services.find_dish(session, "chicken biryani", max_distance_km=-1)


def test_find_dish_returns_nothing_for_unknown_dish(session):
    result = services.find_dish(session, "unknown dish")
    assert result.cards == []
    assert result.best_venue_id is None


def test_find_dish_uses_home_coordinates_for_distance(session):
    services.update_profile(session, "Home", "12.9716", "77.5946")
    services.record_meal(session, meal(latitude=12.9750, longitude=77.5900))
    services.record_meal(session, meal(venue_name="Far Place", area="Elsewhere",
                                       latitude=13.5, longitude=78.5))
    result = services.find_dish(session, "chicken biryani", sort="nearest")
    assert result.cards[0].venue_name == "Sample Biryani House"
    assert result.cards[0].distance_km is not None
    assert result.cards[0].distance_km < result.cards[1].distance_km
    assert result.best_venue_id == result.cards[0].venue_id
