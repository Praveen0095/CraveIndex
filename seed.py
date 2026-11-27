"""Load sample data for local testing.

Usage:
    python seed.py            load sample data if the database is empty
    python seed.py --reset    drop every table and load the sample data again
"""

from __future__ import annotations

import argparse
from datetime import timedelta

from sqlalchemy import func, select

from app import services
from app.config import get_database_url
from app.db import Database
from app.models import Venue
from app.timeutil import today_local

SAMPLE_HOME = {"area": "Sample home area", "latitude": 12.9716, "longitude": 77.5946}

# name, area, latitude, longitude (coordinates may be None)
SAMPLE_VENUES = [
    ("Sample Biryani House", "Old Town", 12.9750, 77.5900),
    ("Dum Corner", "Old Town", 12.9790, 77.6010),
    ("Night Kitchen", "Ring Road", 12.9352, 77.6245),
    ("Spice Lane", "Indiranagar", 12.9719, 77.6412),
    ("Roadside Rice", "Market Street", None, None),
]

# venue index, dish, amount, days ago, rating, note
SAMPLE_MEALS = [
    (0, "chicken biryani", 180, 2, 4, "Extra raita"),
    (0, "mutton biryani", 320, 20, 5, None),
    (1, "chicken biryani", 150, 6, 3, None),
    (2, "chicken biryani", 210, 1, 4, None),
    (2, "egg biryani", 120, 9, None, None),
    (3, "veg biryani", 140, 4, 4, None),
    (4, "chicken biryani", 95, 12, 3, "Quick lunch"),
    (4, "egg biryani", 80, 30, None, None),
]

# venue name, area, dish, amount, days ago, latitude, longitude
SAMPLE_PENDING = [
    ("Pending Diner", "Old Town", "chicken biryani", 160, 1, 12.9760, 77.5910),
    ("Unknown Stall", "Market Street", "veg biryani", 90, 3, None, None),
]


def seed(db: Database, reset: bool = False) -> str:
    if reset:
        db.drop_all()
    db.create_all()

    with db.session() as session:
        existing = session.scalar(select(func.count()).select_from(Venue)) or 0
        if existing and not reset:
            return "Sample data is already present. Run with --reset to load it again."

        today = today_local()
        services.update_profile(
            session,
            SAMPLE_HOME["area"],
            SAMPLE_HOME["latitude"],
            SAMPLE_HOME["longitude"],
        )

        venues = SAMPLE_VENUES
        for index, dish, amount, days_ago, rating, note in SAMPLE_MEALS:
            name, area, latitude, longitude = venues[index]
            meal = services.build_meal_input(
                venue_name=name,
                area=area,
                dish_name=dish,
                amount=amount,
                meal_date=today - timedelta(days=days_ago),
                rating=rating,
                note=note,
                latitude=latitude,
                longitude=longitude,
                today=today,
            )
            services.record_meal(session, meal)

        for name, area, dish, amount, days_ago, latitude, longitude in SAMPLE_PENDING:
            meal = services.build_meal_input(
                venue_name=name,
                area=area,
                dish_name=dish,
                amount=amount,
                meal_date=today - timedelta(days=days_ago),
                latitude=latitude,
                longitude=longitude,
                today=today,
            )
            services.queue_meal(session, meal)

    return (
        f"Loaded {len(SAMPLE_VENUES)} venues, {len(SAMPLE_MEALS)} meals, "
        f"and {len(SAMPLE_PENDING)} pending entries."
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Load Craving Index sample data.")
    parser.add_argument("--reset", action="store_true", help="drop all tables first")
    args = parser.parse_args()

    db = Database(get_database_url())
    try:
        print(seed(db, reset=args.reset))
    finally:
        db.dispose()


if __name__ == "__main__":
    main()
