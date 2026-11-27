"""Application assembly: the web app, the MCP endpoint, and their shared lifespan."""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.auth import BearerAuthMiddleware
from app.config import Settings
from app.db import Database
from app.mcp_server import build_mcp
from app.web import LoginRequired, build_router

STATIC_DIR = Path(__file__).parent / "static"


class RootApp:
    """Routes /mcp to the bearer-protected MCP app and everything else to the web app."""

    def __init__(self, web_app, mcp_app) -> None:
        self.web_app = web_app
        self.mcp_app = mcp_app

    async def __call__(self, scope, receive, send) -> None:
        path = scope.get("path", "")
        if scope["type"] == "http" and (path == "/mcp" or path.startswith("/mcp/")):
            await self.mcp_app(scope, receive, send)
        else:
            await self.web_app(scope, receive, send)


async def _login_redirect(request: Request, exc: LoginRequired) -> RedirectResponse:
    return RedirectResponse("/login", status_code=303)


def create_app(settings: Settings | None = None) -> RootApp:
    settings = settings or Settings.from_env()
    db = Database(settings.database_url)
    mcp = build_mcp(db, settings.mcp_allowed_hosts)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        db.create_all()
        # The MCP session manager must run for the lifetime of the app.
        async with mcp.session_manager.run():
            yield
        db.dispose()

    web = FastAPI(
        title="Craving Index",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    web.state.settings = settings
    web.state.db = db
    web.add_exception_handler(LoginRequired, _login_redirect)
    web.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")
    web.include_router(build_router())

    mcp_app = BearerAuthMiddleware(mcp.streamable_http_app(), settings.app_token)
    return RootApp(web, mcp_app)
