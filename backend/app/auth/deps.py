from __future__ import annotations

import time
from dataclasses import dataclass

import httpx
from fastapi import Request

from app.core.config import get_settings
from app.core.errors import AppError


@dataclass(frozen=True)
class AuthUser:
    id: str
    email: str | None
    access_token: str


_cache: dict[str, tuple[float, AuthUser | None]] = {}
TOKEN_TTL = 60.0


async def _verify_with_supabase(token: str) -> AuthUser | None:
    settings = get_settings()
    if not settings.supabase_configured:
        return None
    cached = _cache.get(token)
    if cached and cached[0] > time.monotonic():
        return cached[1]
    async with httpx.AsyncClient(timeout=10.0) as client:
        response = await client.get(
            f"{settings.supabase_url.rstrip('/')}/auth/v1/user",
            headers={
                "Authorization": f"Bearer {token}",
                "apikey": settings.supabase_anon_key,
            },
        )
    if response.status_code != 200:
        _cache[token] = (time.monotonic() + TOKEN_TTL, None)
        return None
    payload = response.json()
    user_id = payload.get("id")
    if not user_id:
        return None
    user = AuthUser(id=str(user_id), email=payload.get("email"), access_token=token)
    if len(_cache) > 500:
        _cache.clear()
    _cache[token] = (time.monotonic() + TOKEN_TTL, user)
    return user


async def user_optional(request: Request) -> AuthUser | None:
    settings = get_settings()
    header = request.headers.get("authorization", "")
    if not header:
        if settings.allow_guest:
            return None
        raise AppError("auth_required", "Sign in to use this service.", 401)
    if not header.lower().startswith("bearer "):
        raise AppError("invalid_token", "The authorization header is malformed.", 401)
    token = header.split(" ", 1)[1].strip()
    if not token:
        raise AppError("invalid_token", "The authorization token is empty.", 401)
    if not settings.supabase_configured:
        if settings.allow_guest:
            return None
        raise AppError("auth_not_configured", "Authentication is not configured on the server.", 503)
    user = await _verify_with_supabase(token)
    if user is None:
        raise AppError("invalid_token", "Your session is not valid. Sign in again.", 401)
    return user


async def user_required(request: Request) -> AuthUser:
    user = await user_optional(request)
    if user is None:
        raise AppError("auth_required", "Sign in to use this feature.", 401)
    return user


def clear_auth_cache() -> None:
    _cache.clear()
