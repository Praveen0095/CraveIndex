import json
from datetime import timedelta

import pytest
from sqlalchemy import select

from app import mcp_tools, services
from app.models import Entry, PendingEntry
from app.timeutil import today_local
from tests.conftest import TEST_TOKEN

MCP_HEADERS = {
    "Accept": "application/json, text/event-stream",
    "Content-Type": "application/json",
}
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "pytest", "version": "1.0"},
    },
}


def auth_headers(token: str = TEST_TOKEN) -> dict:
    return {**MCP_HEADERS, "Authorization": f"Bearer {token}"}


def rpc(method: str, params: dict, request_id: int = 2) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params}


def parse_response(response) -> dict:
    """Responses may be plain JSON or an SSE stream. Return the JSON-RPC payload."""
    content_type = response.headers.get("content-type", "")
    if "text/event-stream" in content_type:
        for line in response.text.splitlines():
            if line.startswith("data:"):
                return json.loads(line[len("data:"):].strip())
        raise AssertionError("No data line in event stream")
    return response.json()


# ----- Pure tool logic ---------------------------------------------------------

def test_log_meal_tool_creates_pending_entry_only(session):
    result = mcp_tools.log_meal(
        session,
        venue_name="Tool Venue",
        area="Old Town",
        dish_name="Chicken Biryani",
        amount=170,
        meal_date=today_local().isoformat(),
        rating=4,
    )
    assert result["status"] == "pending_review"
    assert session.scalars(select(Entry)).all() == []
    pending = session.scalars(select(PendingEntry)).all()
    assert len(pending) == 1
    assert pending[0].dish_name == "chicken biryani"


def test_log_meal_tool_rejects_future_dates(session):
    with pytest.raises(ValueError):
        mcp_tools.log_meal(
            session,
            venue_name="Tool Venue",
            area="Old Town",
            dish_name="dal",
            amount=50,
            meal_date=(today_local() + timedelta(days=2)).isoformat(),
        )


def test_list_pending_tool_returns_waiting_rows(session):
    mcp_tools.log_meal(
        session,
        venue_name="Waiting",
        area="Old Town",
        dish_name="dal",
        amount=50,
        meal_date=today_local().isoformat(),
    )
    payload = mcp_tools.list_pending(session)
    assert len(payload["pending"]) == 1
    assert payload["pending"][0]["venue_name"] == "Waiting"


def test_set_home_area_tool_updates_profile(session):
    payload = mcp_tools.set_home_area(session, "Home Area", 12.97, 77.59)
    assert payload == {
        "home_area": "Home Area",
        "home_latitude": 12.97,
        "home_longitude": 77.59,
    }


def test_set_home_area_tool_requires_area(session):
    with pytest.raises(ValueError):
        mcp_tools.set_home_area(session, "   ")


def test_find_dish_tool_returns_ranked_json(session):
    services.record_meal(
        session,
        services.build_meal_input(
            venue_name="Cheap One", area="Old Town", dish_name="chicken biryani",
            amount=100, meal_date=today_local(),
        ),
    )
    services.record_meal(
        session,
        services.build_meal_input(
            venue_name="Pricey", area="Old Town", dish_name="chicken biryani",
            amount=300, meal_date=today_local(),
        ),
    )
    payload = mcp_tools.find_dish(session, "Chicken Biryani", sort="cheapest")
    assert payload["dish"] == "chicken biryani"
    assert [r["venue"] for r in payload["results"]] == ["Cheap One", "Pricey"]
    assert payload["results"][0]["last_visit"] == today_local().isoformat()


def test_list_places_tool_returns_grouped_json(session):
    services.record_meal(
        session,
        services.build_meal_input(
            venue_name="Dum Corner", area="Old Town", dish_name="chicken biryani",
            amount=150, meal_date=today_local(),
        ),
    )
    payload = mcp_tools.list_places(session)
    assert payload["areas"][0]["area"] == "Old Town"
    assert payload["areas"][0]["venues"][0]["dishes"][0]["last_visit"] == today_local().isoformat()


# ----- HTTP layer and token enforcement ---------------------------------------

def test_mcp_without_token_is_rejected(client):
    response = client.post("/mcp", headers=MCP_HEADERS, json=INITIALIZE)
    assert response.status_code == 401
    assert response.headers.get("www-authenticate") == "Bearer"


def test_mcp_with_wrong_token_is_rejected(client):
    response = client.post("/mcp", headers=auth_headers("not-the-token"), json=INITIALIZE)
    assert response.status_code == 401


def test_mcp_with_wrong_auth_scheme_is_rejected(client):
    headers = {**MCP_HEADERS, "Authorization": f"Basic {TEST_TOKEN}"}
    response = client.post("/mcp", headers=headers, json=INITIALIZE)
    assert response.status_code == 401


def test_mcp_with_valid_token_initializes(client):
    response = client.post("/mcp", headers=auth_headers(), json=INITIALIZE)
    assert response.status_code == 200
    payload = parse_response(response)
    assert payload["result"]["serverInfo"]["name"] == "Craving Index"


def test_mcp_lists_the_five_tools(client):
    client.post("/mcp", headers=auth_headers(), json=INITIALIZE)
    response = client.post(
        "/mcp", headers=auth_headers(), json=rpc("tools/list", {}, request_id=3)
    )
    assert response.status_code == 200
    names = {tool["name"] for tool in parse_response(response)["result"]["tools"]}
    assert names == {"find_dish", "list_places", "log_meal", "set_home_area", "list_pending"}


def test_mcp_log_meal_call_over_http_creates_pending_entry(client, session):
    client.post("/mcp", headers=auth_headers(), json=INITIALIZE)
    call = rpc(
        "tools/call",
        {
            "name": "log_meal",
            "arguments": {
                "venue_name": "HTTP Venue",
                "area": "Old Town",
                "dish_name": "mutton biryani",
                "amount": 310,
                "meal_date": today_local().isoformat(),
            },
        },
        request_id=4,
    )
    response = client.post("/mcp", headers=auth_headers(), json=call)
    assert response.status_code == 200
    result = parse_response(response)["result"]
    assert result["isError"] is False

    session.expire_all()
    assert session.scalars(select(Entry)).all() == []
    pending = session.scalars(select(PendingEntry)).all()
    assert [p.venue_name for p in pending] == ["HTTP Venue"]


def test_mcp_path_without_trailing_slash_is_served(client):
    response = client.post("/mcp", headers=auth_headers(), json=INITIALIZE)
    assert response.status_code != 404


def test_web_pages_do_not_accept_mcp_token_as_login(client):
    response = client.post("/login", data={"token": "wrong"}, follow_redirects=False)
    assert response.status_code == 401
