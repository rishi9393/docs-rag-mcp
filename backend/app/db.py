"""PostgreSQL + pgvector connection pooling helper.

Uses ``psycopg_pool.ConnectionPool`` with a small pool size suited for
Supabase's free-tier Session pooler (port 5432). ``prepare_threshold=None``
keeps connections safe behind PgBouncer / Transaction poolers too.
"""

from __future__ import annotations

import logging
from contextlib import contextmanager
from threading import Lock
from typing import Iterator

import psycopg
from pgvector.psycopg import register_vector
from psycopg_pool import ConnectionPool

from app.config import get_settings

logger = logging.getLogger(__name__)

_pool: ConnectionPool | None = None
_pool_lock = Lock()


def _configure_connection(conn: psycopg.Connection) -> None:
    """Register pgvector adapters on each newly created pool connection."""
    register_vector(conn)


def get_pool() -> ConnectionPool:
    """Lazily initialize and return the global connection pool."""
    global _pool
    if _pool is not None:
        return _pool

    with _pool_lock:
        if _pool is None:
            settings = get_settings()
            _pool = ConnectionPool(
                conninfo=settings.database_url,
                min_size=1,
                max_size=5,
                timeout=10.0,
                open=True,
                kwargs={
                    "connect_timeout": 10,
                    "prepare_threshold": None,
                },
                configure=_configure_connection,
            )
            logger.info("Initialized PostgreSQL connection pool (max_size=5).")
    return _pool


@contextmanager
def get_connection() -> Iterator[psycopg.Connection]:
    """Borrow a pgvector-enabled PostgreSQL connection from the pool."""
    pool = get_pool()
    with pool.connection() as conn:
        yield conn


def close_pool() -> None:
    """Close the connection pool cleanly during application shutdown."""
    global _pool
    with _pool_lock:
        if _pool is not None:
            _pool.close()
            _pool = None
            logger.info("Closed PostgreSQL connection pool.")
