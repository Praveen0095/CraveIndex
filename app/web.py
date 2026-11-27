"""Web pages: login, menu, log a meal, my places, dish finder, profile, and review."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app import services
from app.auth import (
    SESSION_COOKIE,
    SESSION_MAX_AGE,
    is_valid_session,
    make_session_value,
    token_matches,
)
from app.scoring import SORT_MODES
from app.services import InputError
from app.timeutil import today_local

TEMPLATES_DIR = Path(__file__).parent / "templates"
templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
templates.env.filters["fmt_date"] = lambda d: d.strftime("%d %b %Y") if d else ""
templates.env.filters["rupees"] = lambda v: f"₹{v:,.2f}"


class LoginRequired(Exception):
    """Raised when a protected page is visited without a valid session cookie."""


def get_db(request: Request):
    with request.app.state.db.session() as session:
        yield session


def require_login(request: Request) -> None:
    token = request.app.state.settings.app_token
    if not is_valid_session(token, request.cookies.get(SESSION_COOKIE)):
        raise LoginRequired()


def _default_log_values() -> dict:
    return {
        "venue_name": "",
        "area": "",
        "dish_name": "",
        "amount": "",
        "meal_date": today_local().isoformat(),
        "rating": "",
        "note": "",
        "latitude": "",
        "longitude": "",
    }


def _render_log(
    request: Request,
    db: Session,
    values: dict,
    message: str | None = None,
    error: str | None = None,
):
    return templates.TemplateResponse(
        request,
        "log.html",
        {
            "values": values,
            "message": message,
            "error": error,
            "venue_names": services.list_venue_names(db),
            "area_names": services.list_area_names(db),
            "dish_names": services.list_dish_names(db),
            "today": today_local().isoformat(),
        },
    )


def _render_review(
    request: Request,
    db: Session,
    message: str | None = None,
    error: str | None = None,
):
    return templates.TemplateResponse(
        request,
        "review.html",
        {
            "pending": services.list_pending(db),
            "message": message,
            "error": error,
        },
    )


def build_router() -> APIRouter:
    router = APIRouter()
    protected = APIRouter(dependencies=[Depends(require_login)])

    @router.get("/healthz")
    def healthz() -> dict:
        return {"status": "ok"}

    # ----- Login and logout ------------------------------------------------

    @router.get("/login", response_class=HTMLResponse)
    def login_page(request: Request):
        return templates.TemplateResponse(request, "login.html", {"error": None})

    @router.post("/login")
    def login(request: Request, token: str = Form(default="")):
        settings = request.app.state.settings
        if not token_matches(settings.app_token, token):
            return templates.TemplateResponse(
                request,
                "login.html",
                {"error": "That token is not correct."},
                status_code=401,
            )
        response = RedirectResponse("/", status_code=303)
        response.set_cookie(
            SESSION_COOKIE,
            make_session_value(settings.app_token),
            max_age=SESSION_MAX_AGE,
            httponly=True,
            secure=settings.cookie_secure,
            samesite="lax",
        )
        return response

    @router.post("/logout")
    def logout(request: Request):
        response = RedirectResponse("/login", status_code=303)
        response.delete_cookie(
            SESSION_COOKIE,
            httponly=True,
            secure=request.app.state.settings.cookie_secure,
            samesite="lax",
        )
        return response

    # ----- Protected pages -------------------------------------------------

    @protected.get("/", response_class=HTMLResponse)
    def menu(request: Request, db: Session = Depends(get_db)):
        return templates.TemplateResponse(
            request,
            "menu.html",
            {"pending_count": services.count_pending(db)},
        )

    @protected.get("/log", response_class=HTMLResponse)
    def log_page(request: Request, db: Session = Depends(get_db)):
        return _render_log(request, db, _default_log_values())

    @protected.post("/log", response_class=HTMLResponse)
    def log_submit(
        request: Request,
        db: Session = Depends(get_db),
        venue_name: str = Form(default=""),
        area: str = Form(default=""),
        dish_name: str = Form(default=""),
        amount: str = Form(default=""),
        meal_date: str = Form(default=""),
        rating: str = Form(default=""),
        note: str = Form(default=""),
        latitude: str = Form(default=""),
        longitude: str = Form(default=""),
    ):
        values = {
            "venue_name": venue_name,
            "area": area,
            "dish_name": dish_name,
            "amount": amount,
            "meal_date": meal_date,
            "rating": rating,
            "note": note,
            "latitude": latitude,
            "longitude": longitude,
        }
        try:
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
        except InputError as exc:
            return _render_log(request, db, values, error=str(exc))

        services.record_meal(db, meal)
        message = (
            f"Saved {services.normalize_key(meal.dish_name)} at {meal.venue_name} ({meal.area}) "
            f"for ₹{meal.amount:,.2f}."
        )
        return _render_log(request, db, _default_log_values(), message=message)

    @protected.get("/places", response_class=HTMLResponse)
    def places_page(request: Request, db: Session = Depends(get_db)):
        return templates.TemplateResponse(
            request,
            "places.html",
            {"groups": services.list_places(db)},
        )

    @protected.get("/finder", response_class=HTMLResponse)
    def finder_page(
        request: Request,
        db: Session = Depends(get_db),
        dish: str = Query(default=""),
        max_amount: str = Query(default=""),
        max_distance_km: str = Query(default=""),
        sort: str = Query(default="cheapest"),
    ):
        sort_mode = sort if sort in SORT_MODES else "cheapest"
        context = {
            "dishes": services.list_dish_names(db),
            "selected_dish": dish.strip(),
            "max_amount": max_amount,
            "max_distance_km": max_distance_km,
            "sort": sort_mode,
            "items": None,
            "error": None,
        }
        if dish.strip():
            try:
                ranked = services.find_dish(
                    db,
                    dish,
                    max_amount=max_amount,
                    max_distance_km=max_distance_km,
                    sort=sort_mode,
                )
                context["items"] = [
                    {"candidate": c, "is_best": c.venue_id == ranked.best_venue_id}
                    for c in ranked.cards
                ]
            except InputError as exc:
                context["error"] = str(exc)
        return templates.TemplateResponse(request, "finder.html", context)

    @protected.get("/profile", response_class=HTMLResponse)
    def profile_page(request: Request, db: Session = Depends(get_db)):
        profile = services.get_profile(db)
        return templates.TemplateResponse(
            request,
            "profile.html",
            {"profile": profile, "error": None, "message": None},
        )

    @protected.post("/profile", response_class=HTMLResponse)
    def profile_submit(
        request: Request,
        db: Session = Depends(get_db),
        home_area: str = Form(default=""),
        home_latitude: str = Form(default=""),
        home_longitude: str = Form(default=""),
    ):
        try:
            profile = services.update_profile(db, home_area, home_latitude, home_longitude)
        except InputError as exc:
            return templates.TemplateResponse(
                request,
                "profile.html",
                {
                    "profile": {
                        "home_area": home_area,
                        "home_latitude": home_latitude,
                        "home_longitude": home_longitude,
                    },
                    "error": str(exc),
                    "message": None,
                },
            )
        return templates.TemplateResponse(
            request,
            "profile.html",
            {"profile": profile, "error": None, "message": "Home details saved."},
        )

    @protected.get("/review", response_class=HTMLResponse)
    def review_page(request: Request, db: Session = Depends(get_db)):
        return _render_review(request, db)

    @protected.post("/review/{pending_id}/save", response_class=HTMLResponse)
    def review_save(
        pending_id: int,
        request: Request,
        db: Session = Depends(get_db),
        latitude: str = Form(default=""),
        longitude: str = Form(default=""),
    ):
        try:
            entry = services.approve_pending(db, pending_id, latitude, longitude)
        except InputError as exc:
            return _render_review(request, db, error=str(exc))
        message = f"Saved {entry.dish.name} at {entry.venue.name}."
        return _render_review(request, db, message=message)

    @protected.post("/review/{pending_id}/discard", response_class=HTMLResponse)
    def review_discard(
        pending_id: int,
        request: Request,
        db: Session = Depends(get_db),
    ):
        removed = services.discard_pending(db, pending_id)
        message = "Discarded." if removed else "That entry was already gone."
        return _render_review(request, db, message=message)

    router.include_router(protected)
    return router
