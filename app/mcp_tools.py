"""MCP tool logic as plain functions that return JSON-ready dicts. No AI is involved.

The FastMCP registration in mcp_server.py wraps these functions.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from app import services
from app.models import PendingEntry, Profile
from app.scoring import Candidate


def jsonable(value):
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, dict):
        return {key: jsonable(item) for key, item in value.items()}
    if isinstance(value, list):
        return [jsonable(item) for item in value]
    return value


def _candidate_json(candidate: Candidate, best_venue_id: int | None) -> dict:
    return {
        "venue_id": candidate.venue_id,
        "venue": candidate.venue_name,
        "area": candidate.area,
        "latitude": candidate.latitude,
        "longitude": candidate.longitude,
        "amount": candidate.amount,
        "distance_km": None if candidate.distance_km is None else round(candidate.distance_km, 3),
        "last_visit": candidate.last_visit.isoformat(),
        "rating": candidate.rating,
        "is_best_pick": candidate.venue_id == best_venue_id,
    }


def _pending_json(pending: PendingEntry) -> dict:
    return {
        "id": pending.id,
        "venue_name": pending.venue_name,
        "area": pending.area,
        "dish_name": pending.dish_name,
        "latitude": pending.latitude,
        "longitude": pending.longitude,
        "amount": pending.amount,
        "meal_date": pending.meal_date.isoformat(),
        "rating": pending.rating,
        "note": pending.note,
        "created_at": pending.created_at.isoformat() if pending.created_at else None,
    }


def _profile_json(profile: Profile) -> dict:
    return {
        "home_area": profile.home_area,
        "home_latitude": profile.home_latitude,
        "home_longitude": profile.home_longitude,
    }


def find_dish(
    session: Session,
    dish_name: str,
    max_amount: float | None = None,
    max_distance_km: float | None = None,
    sort: str = "cheapest",
) -> dict:
    ranked = services.find_dish(
        session,
        dish_name,
        max_amount=max_amount,
        max_distance_km=max_distance_km,
        sort=sort,
    )
    return {
        "dish": services.normalize_key(dish_name),
        "sort": ranked.sort,
        "best_pick_venue_id": ranked.best_venue_id,
        "results": [_candidate_json(c, ranked.best_venue_id) for c in ranked.cards],
    }


def list_places(session: Session, area: str | None = None) -> dict:
    return {"areas": jsonable(services.list_places(session, area))}


def log_meal(
    session: Session,
    venue_name: str,
    area: str,
    dish_name: str,
    amount: float,
    meal_date: str,
    rating: int | None = None,
    note: str | None = None,
    latitude: float | None = None,
    longitude: float | None = None,
) -> dict:
    meal = services.build_meal_input(
        venue_name=venue_name,
        area=area,
        dish_name=dish_name,
        amount=amount,
        meal_date=meal_date,
        rating=rating,
        note=note,
        latitude=latitude,
        longitude=longitude,
    )
    pending = services.queue_meal(session, meal)
    return {
        "status": "pending_review",
        "pending_id": pending.id,
        "message": "Saved as a pending entry. It counts only after it is saved on the Review page.",
    }


def set_home_area(
    session: Session,
    area: str,
    latitude: float | None = None,
    longitude: float | None = None,
) -> dict:
    profile = services.update_profile(
        session, area, latitude, longitude, require_area=True
    )
    return _profile_json(profile)


def list_pending(session: Session) -> dict:
    return {"pending": [_pending_json(p) for p in services.list_pending(session)]}
