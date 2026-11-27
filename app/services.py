"""Business logic: validation, saving, review flow, profile, and queries.

Functions here commit their own work so each call is one complete operation.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app import scoring
from app.config import MAX_AMOUNT, MAX_RATING, MAX_TEXT_LENGTH, MIN_RATING
from app.models import Dish, Entry, PendingEntry, Profile, Venue
from app.timeutil import today_local

PROFILE_ID = 1


class InputError(ValueError):
    """Input failed validation. The message is safe to show to the user."""


# ---------------------------------------------------------------------------
# Validation helpers
# ---------------------------------------------------------------------------

def normalize_key(text: str) -> str:
    """Lowercase, trim, and collapse internal whitespace. Used for matching."""
    return " ".join(text.lower().split())


def clean_text(
    value: object,
    field: str,
    *,
    required: bool = False,
    max_length: int = MAX_TEXT_LENGTH,
) -> str | None:
    text = "" if value is None else str(value).strip()
    if not text:
        if required:
            raise InputError(f"{field} is required.")
        return None
    if len(text) > max_length:
        raise InputError(f"{field} must be {max_length} characters or fewer.")
    return text


def parse_float(value: object, field: str) -> float | None:
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        if value == "":
            return None
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise InputError(f"{field} must be a number.")
    if not math.isfinite(number):
        raise InputError(f"{field} must be a number.")
    return number


def parse_amount(value: object) -> float:
    amount = parse_float(value, "Amount")
    if amount is None:
        raise InputError("Amount is required.")
    if amount <= 0 or amount > MAX_AMOUNT:
        raise InputError(
            f"Amount must be greater than 0 and no more than {MAX_AMOUNT:g}."
        )
    return amount


def parse_meal_date(value: object, today: date | None = None) -> date:
    today = today or today_local()
    if isinstance(value, datetime):
        value = value.date()
    if isinstance(value, date):
        parsed = value
    else:
        text = "" if value is None else str(value).strip()
        if not text:
            raise InputError("Meal date is required.")
        try:
            parsed = date.fromisoformat(text)
        except ValueError:
            raise InputError("Meal date must be a valid date in YYYY-MM-DD form.")
    if parsed > today:
        raise InputError("Meal date cannot be in the future.")
    return parsed


def parse_rating(value: object) -> int | None:
    if value is None:
        return None
    if isinstance(value, str):
        value = value.strip()
        if value == "":
            return None
    try:
        rating = int(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        raise InputError(f"Rating must be a whole number from {MIN_RATING} to {MAX_RATING}.")
    if not MIN_RATING <= rating <= MAX_RATING:
        raise InputError(f"Rating must be from {MIN_RATING} to {MAX_RATING}.")
    return rating


def parse_coordinates(latitude: object, longitude: object) -> tuple[float | None, float | None]:
    lat = parse_float(latitude, "Latitude")
    lon = parse_float(longitude, "Longitude")
    if (lat is None) != (lon is None):
        raise InputError("Enter both latitude and longitude, or leave both blank.")
    if lat is not None and lon is not None:
        if not -90 <= lat <= 90:
            raise InputError("Latitude must be between -90 and 90.")
        if not -180 <= lon <= 180:
            raise InputError("Longitude must be between -180 and 180.")
    return lat, lon


@dataclass(frozen=True)
class MealInput:
    venue_name: str
    area: str
    dish_name: str
    amount: float
    meal_date: date
    rating: int | None
    note: str | None
    latitude: float | None
    longitude: float | None


def build_meal_input(
    *,
    venue_name: object,
    area: object,
    dish_name: object,
    amount: object,
    meal_date: object,
    rating: object = None,
    note: object = None,
    latitude: object = None,
    longitude: object = None,
    today: date | None = None,
) -> MealInput:
    lat, lon = parse_coordinates(latitude, longitude)
    return MealInput(
        venue_name=clean_text(venue_name, "Venue name", required=True) or "",
        area=clean_text(area, "Area", required=True) or "",
        dish_name=clean_text(dish_name, "Dish name", required=True) or "",
        amount=parse_amount(amount),
        meal_date=parse_meal_date(meal_date, today),
        rating=parse_rating(rating),
        note=clean_text(note, "Note"),
        latitude=lat,
        longitude=lon,
    )


# ---------------------------------------------------------------------------
# Upserts and saving
# ---------------------------------------------------------------------------

def get_or_create_dish(session: Session, name: str) -> Dish:
    key = normalize_key(name)
    dish = session.scalar(select(Dish).where(Dish.name == key))
    if dish is None:
        dish = Dish(name=key)
        session.add(dish)
        session.flush()
    return dish


def get_or_create_venue(
    session: Session,
    name: str,
    area: str,
    latitude: float | None = None,
    longitude: float | None = None,
) -> Venue:
    name_key = normalize_key(name)
    area_key = normalize_key(area)
    venue = session.scalar(
        select(Venue).where(Venue.name_key == name_key, Venue.area_key == area_key)
    )
    if venue is None:
        venue = Venue(
            name=name,
            name_key=name_key,
            area=area,
            area_key=area_key,
            latitude=latitude,
            longitude=longitude,
        )
        session.add(venue)
        session.flush()
    elif latitude is not None and longitude is not None:
        venue.latitude = latitude
        venue.longitude = longitude
    return venue


def _create_entry(session: Session, meal: MealInput) -> Entry:
    venue = get_or_create_venue(
        session, meal.venue_name, meal.area, meal.latitude, meal.longitude
    )
    dish = get_or_create_dish(session, meal.dish_name)
    entry = Entry(
        venue=venue,
        dish=dish,
        amount=meal.amount,
        meal_date=meal.meal_date,
        rating=meal.rating,
        note=meal.note,
    )
    session.add(entry)
    session.flush()
    return entry


def record_meal(session: Session, meal: MealInput) -> Entry:
    """Save a meal directly as an Entry. Used by the web Log a meal form."""
    entry = _create_entry(session, meal)
    session.commit()
    return entry


def queue_meal(session: Session, meal: MealInput) -> PendingEntry:
    """Save a meal as a PendingEntry only. Used by the log_meal MCP tool."""
    pending = PendingEntry(
        venue_name=meal.venue_name,
        area=meal.area,
        dish_name=normalize_key(meal.dish_name),
        latitude=meal.latitude,
        longitude=meal.longitude,
        amount=meal.amount,
        meal_date=meal.meal_date,
        rating=meal.rating,
        note=meal.note,
    )
    session.add(pending)
    session.commit()
    return pending


def list_pending(session: Session) -> list[PendingEntry]:
    return list(
        session.scalars(select(PendingEntry).order_by(PendingEntry.created_at, PendingEntry.id))
    )


def approve_pending(
    session: Session,
    pending_id: int,
    latitude: object = None,
    longitude: object = None,
) -> Entry:
    """Convert a pending row into Venue, Dish, and Entry, then delete the pending row.

    Coordinates typed in during review win. Blank coordinates keep the pending values.
    """
    pending = session.get(PendingEntry, pending_id)
    if pending is None:
        raise InputError("That pending entry no longer exists.")

    lat, lon = parse_coordinates(latitude, longitude)
    if lat is None:
        lat, lon = pending.latitude, pending.longitude

    meal = build_meal_input(
        venue_name=pending.venue_name,
        area=pending.area,
        dish_name=pending.dish_name,
        amount=pending.amount,
        meal_date=pending.meal_date,
        rating=pending.rating,
        note=pending.note,
        latitude=lat,
        longitude=lon,
    )
    entry = _create_entry(session, meal)
    session.delete(pending)
    session.commit()
    return entry


def discard_pending(session: Session, pending_id: int) -> bool:
    pending = session.get(PendingEntry, pending_id)
    if pending is None:
        return False
    session.delete(pending)
    session.commit()
    return True


# ---------------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------------

def get_profile(session: Session) -> Profile:
    profile = session.get(Profile, PROFILE_ID)
    if profile is None:
        profile = Profile(id=PROFILE_ID)
        session.add(profile)
        session.commit()
    return profile


def update_profile(
    session: Session,
    area: object,
    latitude: object = None,
    longitude: object = None,
    *,
    require_area: bool = False,
) -> Profile:
    home_area = clean_text(area, "Home area", required=require_area)
    lat, lon = parse_coordinates(latitude, longitude)
    profile = get_profile(session)
    profile.home_area = home_area
    profile.home_latitude = lat
    profile.home_longitude = lon
    session.commit()
    return profile


# ---------------------------------------------------------------------------
# Queries
# ---------------------------------------------------------------------------

def list_dish_names(session: Session) -> list[str]:
    return list(session.scalars(select(Dish.name).order_by(Dish.name)))


def list_venue_names(session: Session) -> list[str]:
    return list(session.scalars(select(Venue.name).distinct().order_by(Venue.name)))


def list_area_names(session: Session) -> list[str]:
    return list(session.scalars(select(Venue.area).distinct().order_by(Venue.area)))


def list_places(session: Session, area: str | None = None) -> list[dict]:
    """Venues grouped by area. Each venue lists its dishes with price range and last visit."""
    query = select(Venue).options(selectinload(Venue.entries).selectinload(Entry.dish))
    if area is not None and area.strip():
        query = query.where(Venue.area_key == normalize_key(area))
    query = query.order_by(Venue.area_key, Venue.name_key)

    groups: dict[str, dict] = {}
    for venue in session.scalars(query).all():
        dishes: dict[str, dict] = {}
        for entry in venue.entries:
            dish_name = entry.dish.name
            current = dishes.get(dish_name)
            if current is None:
                dishes[dish_name] = {
                    "name": dish_name,
                    "lowest_amount": entry.amount,
                    "highest_amount": entry.amount,
                    "last_visit": entry.meal_date,
                }
            else:
                current["lowest_amount"] = min(current["lowest_amount"], entry.amount)
                current["highest_amount"] = max(current["highest_amount"], entry.amount)
                current["last_visit"] = max(current["last_visit"], entry.meal_date)

        group = groups.setdefault(venue.area_key, {"area": venue.area, "venues": []})
        group["venues"].append(
            {
                "venue_id": venue.id,
                "name": venue.name,
                "latitude": venue.latitude,
                "longitude": venue.longitude,
                "dishes": sorted(dishes.values(), key=lambda d: d["name"]),
            }
        )
    return list(groups.values())


def find_dish_candidates(session: Session, dish_key: str) -> list[scoring.Candidate]:
    """One candidate per venue, built from that venue's most recent entry for the dish."""
    rows = session.execute(
        select(Entry, Venue)
        .join(Venue, Entry.venue_id == Venue.id)
        .join(Dish, Entry.dish_id == Dish.id)
        .where(Dish.name == dish_key)
    ).all()

    latest: dict[int, tuple[tuple[date, int], Entry, Venue]] = {}
    for entry, venue in rows:
        order = (entry.meal_date, entry.id)
        current = latest.get(venue.id)
        if current is None or order > current[0]:
            latest[venue.id] = (order, entry, venue)

    return [
        scoring.Candidate(
            venue_id=venue.id,
            venue_name=venue.name,
            area=venue.area,
            latitude=venue.latitude,
            longitude=venue.longitude,
            amount=entry.amount,
            last_visit=entry.meal_date,
            rating=entry.rating,
        )
        for _, entry, venue in latest.values()
    ]


def find_dish(
    session: Session,
    dish_name: object,
    max_amount: object = None,
    max_distance_km: object = None,
    sort: str = "cheapest",
) -> scoring.RankedResult:
    key = normalize_key(clean_text(dish_name, "Dish name", required=True) or "")

    if sort not in scoring.SORT_MODES:
        raise InputError("Sort must be cheapest, nearest, or balanced.")

    amount_limit = parse_float(max_amount, "Maximum amount")
    if amount_limit is not None and not 0 < amount_limit <= MAX_AMOUNT:
        raise InputError(
            f"Maximum amount must be greater than 0 and no more than {MAX_AMOUNT:g}."
        )

    distance_limit = parse_float(max_distance_km, "Maximum distance")
    if distance_limit is not None and distance_limit < 0:
        raise InputError("Maximum distance cannot be negative.")

    profile = get_profile(session)
    candidates = scoring.attach_distances(
        find_dish_candidates(session, key),
        profile.home_latitude,
        profile.home_longitude,
    )
    matches = scoring.apply_filters(candidates, amount_limit, distance_limit)
    return scoring.rank_candidates(matches, sort)


def count_pending(session: Session) -> int:
    return session.scalar(select(func.count()).select_from(PendingEntry)) or 0
