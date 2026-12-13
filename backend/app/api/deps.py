from __future__ import annotations

from fastapi import Request

from app.providers.images import ImageProvider
from app.providers.router import ModelRouter
from app.storage.supabase import SupabaseStorage


def get_router(request: Request) -> ModelRouter:
    return request.app.state.router


def get_image_provider(request: Request) -> ImageProvider:
    return request.app.state.images


def get_storage(request: Request) -> SupabaseStorage:
    return request.app.state.storage
