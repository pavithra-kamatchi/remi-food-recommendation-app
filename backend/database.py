"""SQLAlchemy engine and session factory."""

from __future__ import annotations

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from config import DATABASE_URL


engine = create_engine(
    DATABASE_URL,
    connect_args={"check_same_thread": False},  # SQLite needs this for FastAPI
    echo=False,
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)


class Base(DeclarativeBase):
    pass


# Columns added to existing tables after the first release: (table, column, SQL type).
_ADDED_COLUMNS = [
    ("recipes", "key", "VARCHAR(120)"),
    ("recipes", "image_url", "VARCHAR(500)"),
    ("recipes", "source_url", "VARCHAR(500)"),
    ("users", "inventory_updated_at", "DATETIME"),
]


def create_tables() -> None:
    """Create all tables that don't exist yet, and add columns that older databases lack."""
    Base.metadata.create_all(bind=engine)
    existing = {table: {c["name"] for c in inspect(engine).get_columns(table)} for table in {t for t, _, _ in _ADDED_COLUMNS}}
    with engine.begin() as connection:
        for table, column, sql_type in _ADDED_COLUMNS:
            if column not in existing[table]:
                connection.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {sql_type}"))
        connection.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_recipes_key ON recipes (key)"))


def get_db():
    """FastAPI dependency that yields a DB session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
