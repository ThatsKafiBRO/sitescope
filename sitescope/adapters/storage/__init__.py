"""Storage port adapters: SQL (SQLite and PostgreSQL) and an in-memory one for tests."""

from sitescope.adapters.storage.memory import MemoryStorage
from sitescope.adapters.storage.sql import SqlStorage

__all__ = ["MemoryStorage", "SqlStorage"]
