"""Two ways to authenticate, both via `Authorization: Bearer <token>`:

1. User-scoped API key (used by the MCP server / AI agent). Each key maps to
   exactly one Google account, so AI actions are attributed to that user.
2. Frontend service key + `X-User-Email` header. Only the Vercel server-side
   proxy knows this key, and it sets the email from the verified NextAuth
   Google session, so the browser never sees the key.
"""
import hmac
from dataclasses import dataclass

from fastapi import Header, HTTPException

from .config import get_settings


@dataclass(frozen=True)
class User:
    email: str
    name: str
    via: str  # "ai" | "web"


def _eq(a: str, b: str) -> bool:
    return hmac.compare_digest(a.encode(), b.encode())


def current_user(
    authorization: str | None = Header(default=None),
    x_user_email: str | None = Header(default=None),
    x_user_name: str | None = Header(default=None),
) -> User:
    s = get_settings()
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Missing bearer token")
    token = authorization.split(" ", 1)[1].strip()

    for key, info in s.api_keys.items():
        if _eq(token, key):
            return User(email=info["email"], name=info["name"], via="ai")

    if s.frontend_service_key and _eq(token, s.frontend_service_key):
        email = (x_user_email or "").strip().lower()
        if not email:
            raise HTTPException(401, "Missing X-User-Email")
        if s.allowed_emails and email not in s.allowed_emails:
            raise HTTPException(403, f"{email} is not an allowed user of this calendar")
        return User(email=email, name=s.display_name(email, x_user_name or email), via="web")

    raise HTTPException(401, "Invalid token")
