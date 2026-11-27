from collections.abc import AsyncIterator

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import get_settings

_engine: Engine | None = None
_factory: sessionmaker[Session] | None = None


def pool_options() -> dict[str, int]:
    settings = get_settings()
    return {"pool_size": settings.db_pool_size, "max_overflow": settings.db_max_overflow, "pool_timeout": settings.db_pool_timeout}


def build_engine(url: str) -> Engine:
    if url.startswith("sqlite"):
        if ":memory:" in url:
            return create_engine(url, connect_args={"check_same_thread": False}, poolclass=StaticPool)
        return create_engine(url, connect_args={"check_same_thread": False}, **pool_options())
    return create_engine(url, pool_pre_ping=True, pool_recycle=1800, **pool_options())


def get_engine() -> Engine:
    global _engine, _factory
    if _engine is None:
        import app.services.employee_delete  # noqa: F401  every session, in a request or a script, leaves deleted employees out
        _engine = build_engine(get_settings().sqlalchemy_url)
        _factory = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)
    return _engine


async def get_db() -> AsyncIterator[Session]:
    """The request's session. Declared `async` on purpose: a plain (sync) generator dependency is entered and left in the worker-thread pool, so when every thread is busy in an
    endpoint waiting for a connection that a finished request can only give back by getting a thread, the server wedges (the stress test found exactly this). Creating a session
    opens no connection, and closing one only hands the connection back to the pool, so doing both on the event loop is quick."""
    get_engine()
    assert _factory is not None
    db = _factory()
    try:
        yield db
    finally:
        db.close()


def open_session() -> Session:
    """A session for work outside a request (the system log writes its line after the answer has gone out)."""
    get_engine()
    assert _factory is not None
    return _factory()
