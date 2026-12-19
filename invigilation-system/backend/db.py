"""Database setup. Uses DATABASE_URL (Neon Postgres on Vercel); falls back
to a local SQLite file for development on a laptop with limited RAM."""
import os

from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker


def _database_url() -> str:
    url = os.getenv("DATABASE_URL") or os.getenv("POSTGRES_URL") or "sqlite:///./invigilation.db"
    # Neon/Vercel give postgres:// or postgresql:// – use the psycopg3 driver.
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


DATABASE_URL = _database_url()
_is_sqlite = DATABASE_URL.startswith("sqlite")

engine = create_engine(
    DATABASE_URL,
    pool_pre_ping=True,
    # Serverless: keep the pool tiny; Neon's pooler handles concurrency.
    **({"connect_args": {"check_same_thread": False}} if _is_sqlite else {"pool_size": 1, "max_overflow": 2}),
)
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def get_session():
    with SessionLocal() as session:
        yield session
