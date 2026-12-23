"""PostgreSQL access and migration runner."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import Lock
from typing import Any
from weakref import finalize

import psycopg
from algoos_config import Settings
from psycopg.rows import tuple_row
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool


class Database:
    def __init__(self, settings: Settings, *, pool_size: int = 0):
        if not 0 <= pool_size <= 64:
            raise ValueError("database pool_size must be in 0..64")
        self.settings = settings
        self.pool_size = pool_size
        self._pool: ConnectionPool | None = None
        self._pool_lock = Lock()
        self._pool_finalizer = None

    def _get_pool(self) -> ConnectionPool:
        with self._pool_lock:
            if self._pool is None:
                self._pool = ConnectionPool(
                    self.settings.db_dsn, min_size=0, max_size=self.pool_size,
                    kwargs={"connect_timeout": 5}, timeout=5, open=True,
                )
                self._pool_finalizer = finalize(self, self._pool.close)
            return self._pool

    def close(self) -> None:
        with self._pool_lock:
            if self._pool is not None:
                self._pool.close()
                self._pool = None
                self._pool_finalizer.detach()

    def connect(self, *, row_factory: Any = None) -> psycopg.Connection:
        return psycopg.connect(self.settings.db_dsn, row_factory=row_factory,
                               connect_timeout=5)

    @contextmanager
    def transaction(self, *, row_factory: Any = None) -> Iterator[psycopg.Connection]:
        if self.pool_size:
            with self._get_pool().connection() as connection:
                connection.row_factory = row_factory or tuple_row
                try:
                    yield connection
                finally:
                    connection.row_factory = tuple_row
            return
        connection = self.connect(row_factory=row_factory)
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def migrate(self, directory: Path | None = None) -> list[str]:
        directory = directory or self.settings.migrations_dir
        applied: list[str] = []
        with self.transaction() as connection:
            # API and control can start together. Serialize schema inspection
            # and DDL so a new trigger/index is not installed twice.
            connection.execute("SELECT pg_advisory_xact_lock(184726593)")
            connection.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "version text PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now())")
            done = {row[0] for row in connection.execute(
                "SELECT version FROM schema_migrations").fetchall()}
            for path in sorted(directory.glob("*.sql")):
                if path.name in done:
                    continue
                connection.execute(path.read_text(encoding="utf-8"))
                connection.execute("INSERT INTO schema_migrations(version) VALUES (%s)",
                                   (path.name,))
                applied.append(path.name)
        return applied

    def wait_ready(self, attempts: int = 60) -> None:
        import time

        last: Exception | None = None
        for _ in range(attempts):
            try:
                with self.transaction() as connection:
                    connection.execute("SELECT 1")
                return
            except psycopg.Error as error:  # pragma: no cover - startup wait
                last = error
                time.sleep(0.5)
        raise RuntimeError(f"database is not ready: {last}")


def jsonb(value: Any) -> Jsonb:
    return Jsonb(value)
