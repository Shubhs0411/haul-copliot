"""API authentication and least-privilege authorization.

Two credential types:

* API keys (header ``X-API-Key``) for services and scripts.
    - HAUL_API_KEYS            comma-separated; scopes: query, ingest, eval
    - HAUL_REVIEWER_API_KEYS   comma-separated; scopes: query, hitl:approve
* JWT bearer tokens (header ``Authorization: Bearer <token>``) for users.
    - JWT_SECRET (HS256) required; JWT_ISSUER / JWT_AUDIENCE optional.
    - Scopes come from the space-separated ``scope`` claim (OAuth 2 convention).
    - ``exp`` is required.

Each route needs one scope (see ``required_scope``). Approving a held
recommendation needs ``hitl:approve``, which ordinary service keys do not have,
so an automated caller cannot approve its own output.

Modes:
* AUTH_DISABLED=true     everything open (local development only).
* AUTH_PUBLIC_READ=true  ``query`` routes are open (public demo UI);
                         ingest, eval runs and approvals still need credentials.
If no credentials are configured and auth is not disabled, protected routes fail
closed with 401.
"""

from __future__ import annotations

import hmac
import logging
import os
from dataclasses import dataclass, field

import jwt
from fastapi import Depends, HTTPException, Request, status
from fastapi.security import APIKeyHeader, HTTPAuthorizationCredentials, HTTPBearer

logger = logging.getLogger(__name__)

SCOPE_QUERY = "query"
SCOPE_INGEST = "ingest"
SCOPE_EVAL = "eval"
SCOPE_APPROVE = "hitl:approve"

SERVICE_KEY_SCOPES = frozenset({SCOPE_QUERY, SCOPE_INGEST, SCOPE_EVAL})
REVIEWER_KEY_SCOPES = frozenset({SCOPE_QUERY, SCOPE_APPROVE})

PUBLIC_PATHS = {"/health", "/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect"}

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False, description="Service or reviewer API key")
bearer_scheme = HTTPBearer(auto_error=False, description="JWT with a space-separated `scope` claim")


@dataclass(frozen=True)
class Principal:
    subject: str
    method: str  # "api_key" | "jwt" | "anonymous"
    scopes: frozenset[str] = field(default_factory=frozenset)


def _flag(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes", "on"}


def _keys(name: str) -> list[str]:
    return [k.strip() for k in os.getenv(name, "").split(",") if k.strip()]


def required_scope(method: str, path: str) -> str | None:
    """Map a request to the single scope it needs. None means public."""
    if path in PUBLIC_PATHS:
        return None
    if path.startswith("/v1/compliance/query/hitl/") and path.endswith("/resume"):
        return SCOPE_APPROVE
    if path.startswith("/v1/ingest"):
        return SCOPE_INGEST
    if path == "/v1/eval/run":
        return SCOPE_EVAL
    return SCOPE_QUERY


def _match_api_key(presented: str) -> Principal | None:
    # compare_digest avoids leaking key contents through timing
    for i, key in enumerate(_keys("HAUL_REVIEWER_API_KEYS")):
        if hmac.compare_digest(presented.encode(), key.encode()):
            return Principal(subject=f"reviewer-key-{i}", method="api_key", scopes=REVIEWER_KEY_SCOPES)
    for i, key in enumerate(_keys("HAUL_API_KEYS")):
        if hmac.compare_digest(presented.encode(), key.encode()):
            return Principal(subject=f"service-key-{i}", method="api_key", scopes=SERVICE_KEY_SCOPES)
    return None


def _decode_jwt(token: str) -> Principal:
    secret = os.getenv("JWT_SECRET", "")
    if not secret:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "JWT auth is not configured on this server")
    options = {"require": ["exp", "sub"]}
    kwargs: dict = {"algorithms": ["HS256"], "options": options}
    if os.getenv("JWT_AUDIENCE"):
        kwargs["audience"] = os.getenv("JWT_AUDIENCE")
    if os.getenv("JWT_ISSUER"):
        kwargs["issuer"] = os.getenv("JWT_ISSUER")
    try:
        claims = jwt.decode(token, secret, **kwargs)
    except jwt.ExpiredSignatureError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token expired")
    except jwt.InvalidTokenError as e:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, f"Invalid token: {e}")
    scopes = frozenset(str(claims.get("scope", "")).split())
    return Principal(subject=str(claims["sub"]), method="jwt", scopes=scopes)


def authenticate(
    api_key: str | None, bearer: HTTPAuthorizationCredentials | None
) -> Principal | None:
    if api_key:
        principal = _match_api_key(api_key)
        if principal is None:
            raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid API key")
        return principal
    if bearer and bearer.credentials:
        return _decode_jwt(bearer.credentials)
    return None


def enforce_auth(
    request: Request,
    api_key: str | None = Depends(api_key_header),
    bearer: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> Principal:
    """App-wide dependency: authenticate, then check the route's scope."""
    scope = required_scope(request.method, request.url.path)
    anonymous = Principal(subject="anonymous", method="anonymous")

    if scope is None:
        return anonymous
    if _flag("AUTH_DISABLED"):
        return Principal(subject="auth-disabled", method="anonymous",
                         scopes=frozenset({SCOPE_QUERY, SCOPE_INGEST, SCOPE_EVAL, SCOPE_APPROVE}))

    principal = authenticate(api_key, bearer)
    if principal is None:
        if scope == SCOPE_QUERY and _flag("AUTH_PUBLIC_READ"):
            return anonymous
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Authentication required: send X-API-Key or Authorization: Bearer <JWT>",
            headers={"WWW-Authenticate": "Bearer"},
        )
    if scope not in principal.scopes:
        logger.warning("auth denied: %s (%s) lacks scope %s for %s %s",
                       principal.subject, principal.method, scope, request.method, request.url.path)
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Missing required scope: {scope}")
    request.state.principal = principal
    return principal


def log_auth_mode() -> None:
    if _flag("AUTH_DISABLED"):
        logger.warning("AUTH_DISABLED=true: all endpoints are open. Use only for local development.")
    elif not (_keys("HAUL_API_KEYS") or _keys("HAUL_REVIEWER_API_KEYS") or os.getenv("JWT_SECRET")):
        logger.warning("No API keys or JWT_SECRET configured: protected endpoints will reject all requests.")
