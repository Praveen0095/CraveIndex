"""FastMCP server exposing the five Craving Index tools over streamable HTTP."""

from __future__ import annotations

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from app import mcp_tools
from app.db import Database

INSTRUCTIONS = (
    "Craving Index stores the owner's personal meal records. "
    "Use find_dish to rank places for a dish, list_places to browse venues, "
    "log_meal to propose a new meal for review, set_home_area to set the home location, "
    "and list_pending to see meals waiting for review. Nothing here calls an AI model."
)


def build_mcp(db: Database, allowed_hosts: list[str]) -> FastMCP:
    # DNS rebinding protection stays on. Only the listed host names are accepted.
    # Bearer token auth is enforced separately in front of this app.
    mcp = FastMCP(
        name="Craving Index",
        instructions=INSTRUCTIONS,
        stateless_http=True,
        json_response=True,
        streamable_http_path="/mcp",
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=allowed_hosts,
        ),
    )

    @mcp.tool(
        name="find_dish",
        description=(
            "Rank venues for a dish by cheapest, nearest, or balanced sort. Optional "
            "max_amount and max_distance_km filters. Returns the best pick and up to 10 results."
        ),
    )
    def find_dish(
        dish_name: str,
        max_amount: float | None = None,
        max_distance_km: float | None = None,
        sort: str = "cheapest",
    ) -> dict:
        with db.session() as session:
            return mcp_tools.find_dish(
                session,
                dish_name,
                max_amount=max_amount,
                max_distance_km=max_distance_km,
                sort=sort,
            )

    @mcp.tool(
        name="list_places",
        description="List venues grouped by area, each with its dishes, price range, and last visit.",
    )
    def list_places(area: str | None = None) -> dict:
        with db.session() as session:
            return mcp_tools.list_places(session, area)

    @mcp.tool(
        name="log_meal",
        description=(
            "Propose a meal record. It is saved as a pending entry and does not count until "
            "the owner saves it on the Review page. meal_date uses YYYY-MM-DD."
        ),
    )
    def log_meal(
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
        with db.session() as session:
            return mcp_tools.log_meal(
                session,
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

    @mcp.tool(
        name="set_home_area",
        description="Set the home area and optional home coordinates used for distances.",
    )
    def set_home_area(
        area: str,
        latitude: float | None = None,
        longitude: float | None = None,
    ) -> dict:
        with db.session() as session:
            return mcp_tools.set_home_area(session, area, latitude, longitude)

    @mcp.tool(
        name="list_pending",
        description="List pending meal entries waiting for review.",
    )
    def list_pending() -> dict:
        with db.session() as session:
            return mcp_tools.list_pending(session)

    return mcp
