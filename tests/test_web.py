from datetime import timedelta

from sqlalchemy import select

from app import services
from app.models import Entry, PendingEntry, Venue
from app.timeutil import today_local
from tests.conftest import TEST_TOKEN


def test_healthz_is_public(client):
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_menu_redirects_to_login_without_cookie(client):
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/login"


def test_login_with_wrong_token_is_rejected(client):
    response = client.post("/login", data={"token": "wrong"}, follow_redirects=False)
    assert response.status_code == 401
    assert "not correct" in response.text


def test_login_with_right_token_sets_signed_cookie(client):
    response = client.post("/login", data={"token": TEST_TOKEN}, follow_redirects=False)
    assert response.status_code == 303
    assert "ci_session" in response.headers["set-cookie"]


def test_menu_shows_five_buttons_after_login(logged_in_client):
    response = logged_in_client.get("/")
    assert response.status_code == 200
    for label in ("Log a meal", "My places", "Dish finder", "Review", "Profile"):
        assert label in response.text


def test_logging_a_meal_through_the_form_saves_it(logged_in_client, session):
    today = today_local().isoformat()
    response = logged_in_client.post(
        "/log",
        data={
            "venue_name": "Sample Biryani House",
            "area": "Old Town",
            "dish_name": "Chicken Biryani",
            "amount": "180",
            "meal_date": today,
            "rating": "4",
            "note": "Extra raita",
            "latitude": "",
            "longitude": "",
        },
    )
    assert response.status_code == 200
    assert "Saved chicken biryani at Sample Biryani House" in response.text

    entries = session.scalars(select(Entry)).all()
    assert len(entries) == 1
    assert entries[0].amount == 180
    assert entries[0].dish.name == "chicken biryani"


def test_logging_a_meal_with_invalid_amount_shows_error(logged_in_client, session):
    response = logged_in_client.post(
        "/log",
        data={
            "venue_name": "Spice Lane",
            "area": "Indiranagar",
            "dish_name": "veg biryani",
            "amount": "-5",
            "meal_date": today_local().isoformat(),
        },
    )
    assert response.status_code == 200
    assert "Amount must be greater than 0" in response.text
    assert session.scalars(select(Entry)).all() == []


def test_logging_a_future_date_is_rejected(logged_in_client, session):
    future = (today_local() + timedelta(days=3)).isoformat()
    response = logged_in_client.post(
        "/log",
        data={
            "venue_name": "Spice Lane",
            "area": "Indiranagar",
            "dish_name": "veg biryani",
            "amount": "100",
            "meal_date": future,
        },
    )
    assert "cannot be in the future" in response.text
    assert session.scalars(select(Entry)).all() == []


def test_log_form_offers_existing_venues_and_dishes(logged_in_client, session):
    services.record_meal(
        session,
        services.build_meal_input(
            venue_name="Dum Corner",
            area="Old Town",
            dish_name="Mutton Biryani",
            amount=300,
            meal_date=today_local(),
        ),
    )
    response = logged_in_client.get("/log")
    assert 'value="Dum Corner"' in response.text
    assert 'value="mutton biryani"' in response.text


def test_dish_finder_shows_best_pick_first(logged_in_client, session):
    services.update_profile(session, "Home", "12.9716", "77.5946")
    today = today_local()
    services.record_meal(
        session,
        services.build_meal_input(
            venue_name="Near Place", area="Old Town", dish_name="chicken biryani",
            amount=200, meal_date=today, latitude=12.9720, longitude=77.5950,
        ),
    )
    services.record_meal(
        session,
        services.build_meal_input(
            venue_name="Far Place", area="Elsewhere", dish_name="chicken biryani",
            amount=120, meal_date=today, latitude=13.4, longitude=78.2,
        ),
    )

    response = logged_in_client.get(
        "/finder", params={"dish": "chicken biryani", "sort": "cheapest"}
    )
    assert response.status_code == 200
    assert response.text.count("Best pick") == 1
    # Near Place has the lowest balanced score (about 200 plus a tiny distance penalty),
    # so it is the best pick and its card comes before Far Place.
    best_label = response.text.index("Best pick")
    near_index = response.text.index("Near Place")
    far_index = response.text.index("Far Place")
    assert best_label < near_index < far_index
    assert " km" in response.text


def test_dish_finder_applies_max_amount(logged_in_client, session):
    today = today_local()
    services.record_meal(
        session,
        services.build_meal_input(
            venue_name="Pricey", area="Old Town", dish_name="egg biryani",
            amount=400, meal_date=today,
        ),
    )
    response = logged_in_client.get(
        "/finder", params={"dish": "egg biryani", "max_amount": "200", "sort": "cheapest"}
    )
    assert "No places match these filters" in response.text
    assert "Pricey" not in response.text


def test_dish_finder_shows_unknown_distance_when_no_coordinates(logged_in_client, session):
    services.record_meal(
        session,
        services.build_meal_input(
            venue_name="No Coords", area="Old Town", dish_name="veg biryani",
            amount=90, meal_date=today_local(),
        ),
    )
    response = logged_in_client.get("/finder", params={"dish": "veg biryani"})
    assert "Unknown" in response.text


def test_dish_finder_limits_to_ten_cards(logged_in_client, session):
    today = today_local()
    for index in range(14):
        services.record_meal(
            session,
            services.build_meal_input(
                venue_name=f"Place {index:02d}", area="Old Town", dish_name="dal rice",
                amount=100 + index, meal_date=today,
            ),
        )
    response = logged_in_client.get("/finder", params={"dish": "dal rice", "sort": "cheapest"})
    assert response.text.count('class="card result') == 10


def test_places_page_lists_venues_by_area(logged_in_client, session):
    services.record_meal(
        session,
        services.build_meal_input(
            venue_name="Dum Corner", area="Old Town", dish_name="chicken biryani",
            amount=150, meal_date=today_local(),
        ),
    )
    response = logged_in_client.get("/places")
    assert "Old Town" in response.text
    assert "Dum Corner" in response.text
    assert "chicken biryani" in response.text


def test_profile_save_round_trip(logged_in_client, session):
    response = logged_in_client.post(
        "/profile",
        data={"home_area": "Sample area", "home_latitude": "12.97", "home_longitude": "77.59"},
    )
    assert "Home details saved." in response.text
    profile = services.get_profile(session)
    assert profile.home_area == "Sample area"
    assert profile.home_latitude == 12.97


def test_profile_rejects_half_coordinates(logged_in_client):
    response = logged_in_client.post(
        "/profile",
        data={"home_area": "Sample", "home_latitude": "12.97", "home_longitude": ""},
    )
    assert "Enter both latitude and longitude" in response.text


def test_review_save_converts_pending_entry(logged_in_client, session):
    pending = services.queue_meal(
        session,
        services.build_meal_input(
            venue_name="Pending Diner", area="Old Town", dish_name="chicken biryani",
            amount=160, meal_date=today_local(),
        ),
    )
    pending_id = pending.id

    response = logged_in_client.post(
        f"/review/{pending_id}/save", data={"latitude": "12.976", "longitude": "77.591"}
    )
    assert response.status_code == 200
    assert "Saved chicken biryani at Pending Diner" in response.text

    # The web app used its own session, so drop this session's cached copies first.
    session.expire_all()
    assert session.get(PendingEntry, pending_id) is None
    assert len(session.scalars(select(Entry)).all()) == 1
    venue = session.scalar(select(Venue).where(Venue.name == "Pending Diner"))
    assert venue.latitude == 12.976


def test_review_discard_removes_pending_entry(logged_in_client, session):
    pending = services.queue_meal(
        session,
        services.build_meal_input(
            venue_name="Unwanted", area="Old Town", dish_name="veg biryani",
            amount=90, meal_date=today_local(),
        ),
    )
    response = logged_in_client.post(f"/review/{pending.id}/discard")
    assert "Discarded." in response.text
    assert session.scalars(select(PendingEntry)).all() == []
    assert session.scalars(select(Entry)).all() == []


def test_review_page_lists_pending_rows(logged_in_client, session):
    services.queue_meal(
        session,
        services.build_meal_input(
            venue_name="Waiting Place", area="Old Town", dish_name="egg biryani",
            amount=80, meal_date=today_local(),
        ),
    )
    response = logged_in_client.get("/review")
    assert "Waiting Place" in response.text
    assert "Save" in response.text and "Discard" in response.text


def test_logout_clears_access(logged_in_client):
    logged_in_client.post("/logout", follow_redirects=False)
    response = logged_in_client.get("/places", follow_redirects=False)
    assert response.status_code == 303
