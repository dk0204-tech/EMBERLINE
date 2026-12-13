"""Transitional reads of generated_images.image_base64.

Migration 0003 keeps the legacy column while the staged backfill runs and
migration 0004 eventually drops it. The ORM deliberately does not map the
column any more, so every normal query keeps working once it is gone. This
module is the only code that still reads the column, and it returns None when
the column no longer exists instead of failing the request.
"""

from __future__ import annotations

from sqlalchemy import column, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import GeneratedImage

_IMAGE_TABLE = GeneratedImage.__table__
_MISSING_FLAG = "emberline.legacy_image_column_missing"


def is_missing_column_error(error: BaseException) -> bool:
    """True when the database reports that the legacy column no longer exists."""
    orig = getattr(error, "orig", None)
    state = (
        getattr(orig, "sqlstate", None)
        or getattr(orig, "pgcode", None)
        or getattr(error, "pgcode", None)
    )
    if state == "42703":  # PostgreSQL undefined_column
        return True
    message = str(orig if orig is not None else error).lower()
    if "no such column" in message:  # SQLite
        return True
    return "image_base64" in message and "does not exist" in message


async def legacy_column_available(session: AsyncSession) -> bool:
    """Probe once per session whether the legacy column still exists."""
    if session.info.get(_MISSING_FLAG):
        return False
    stmt = select(column("image_base64")).select_from(_IMAGE_TABLE).limit(0)
    try:
        await session.execute(stmt)
        return True
    except SQLAlchemyError as exc:
        if not is_missing_column_error(exc):
            raise
        session.info[_MISSING_FLAG] = True
        try:
            await session.rollback()
        except SQLAlchemyError:
            pass
        return False


async def read_legacy_image_base64(session: AsyncSession, image_id: str) -> str | None:
    """Return the legacy payload for one image, or None when it is unavailable.

    A missing column (migration 0004 already applied) is treated as "no legacy
    payload" and remembered for the rest of the session; any other database
    error is raised so real failures are not masked.
    """
    if session.info.get(_MISSING_FLAG):
        return None
    stmt = (
        select(column("image_base64"))
        .select_from(_IMAGE_TABLE)
        .where(_IMAGE_TABLE.c.id == image_id)
    )
    try:
        return (await session.execute(stmt)).scalar_one_or_none()
    except SQLAlchemyError as exc:
        if not is_missing_column_error(exc):
            raise
        session.info[_MISSING_FLAG] = True
        try:
            await session.rollback()
        except SQLAlchemyError:
            pass
        return None
