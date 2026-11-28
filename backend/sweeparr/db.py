from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker

from sweeparr.models import Base

_engine: Engine | None = None
_sessionmaker: sessionmaker[Session] | None = None


def init_db(path: Path) -> None:
    global _engine, _sessionmaker
    if _engine is not None:
        _engine.dispose()
    _engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(_engine)
    _sessionmaker = sessionmaker(_engine, expire_on_commit=False)


@contextmanager
def get_session() -> Iterator[Session]:
    if _sessionmaker is None:
        raise RuntimeError("init_db() has not been called")
    session = _sessionmaker()
    try:
        yield session
    finally:
        session.close()
