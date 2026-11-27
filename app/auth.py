"""Authentication for the web pages (signed cookie) and the MCP endpoint (bearer token).

The token itself is never logged or echoed back.
"""

from __future__ import annotations

import hmac

from fastapi.responses import JSONResponse
from itsdangerous import BadSignature, URLSafeTimedSerializer

SESSION_COOKIE = "ci_session"
SESSION_MAX_AGE = 60 * 60 * 24 * 30  # 30 days
_SALT = "craving-index-web-session"
_PAYLOAD = {"ok": True}


def _serializer(token: str) -> URLSafeTimedSerializer:
    # The app token is the signing secret, so changing APP_TOKEN signs everyone out.
    return URLSafeTimedSerializer(token, salt=_SALT)


def make_session_value(token: str) -> str:
    return _serializer(token).dumps(_PAYLOAD)


def is_valid_session(token: str, cookie_value: str | None) -> bool:
    if not cookie_value:
        return False
    try:
        data = _serializer(token).loads(cookie_value, max_age=SESSION_MAX_AGE)
    except BadSignature:
        return False
    return data == _PAYLOAD


def token_matches(expected: str, candidate: str) -> bool:
    return hmac.compare_digest(candidate.strip().encode("utf-8"), expected.encode("utf-8"))


class BearerAuthMiddleware:
    """ASGI wrapper that requires `Authorization: Bearer <token>` on every HTTP request."""

    def __init__(self, app, token: str) -> None:
        self.app = app
        self._token = token.encode("utf-8")

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        if not self._authorized(scope):
            response = JSONResponse(
                {"error": "unauthorized", "detail": "A valid bearer token is required."},
                status_code=401,
                headers={"WWW-Authenticate": "Bearer"},
            )
            await response(scope, receive, send)
            return
        await self.app(scope, receive, send)

    def _authorized(self, scope) -> bool:
        for name, value in scope.get("headers", []):
            if name == b"authorization":
                scheme, _, credentials = value.decode("latin-1").partition(" ")
                if scheme.lower() != "bearer":
                    return False
                return hmac.compare_digest(credentials.strip().encode("utf-8"), self._token)
        return False
