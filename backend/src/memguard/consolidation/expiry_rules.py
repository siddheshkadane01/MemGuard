"""Shared expiry selection rule."""

from datetime import datetime

from sqlalchemy.sql.elements import ColumnElement

from memguard.storage.models import Memory


def expired_memory_filter(now: datetime) -> ColumnElement[bool]:
    """Select active memories whose explicit expiry has arrived."""
    return (Memory.status == "active") & Memory.expires_at.is_not(None) & (Memory.expires_at <= now)
