from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.schema import CreateColumn
from sqlalchemy.orm import Session, sessionmaker

from sweeparr.models import Base

_engine: Engine | None = None
_sessionmaker: sessionmaker[Session] | None = None


def _sql_default(value: object) -> str:
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, (int, float)):
        return str(value)
    return "'" + str(value).replace("'", "''") + "'"


def ensure_columns(engine: Engine) -> list[str]:
    """ALTER TABLE ADD COLUMN for mapped columns missing from existing SQLite tables.

    Returns the added columns as "table.column".
    """
    added: list[str] = []
    with engine.begin() as conn:
        for table in Base.metadata.sorted_tables:
            existing = {row[1] for row in conn.execute(text(f'PRAGMA table_info("{table.name}")'))}
            for col in table.columns:
                if col.name in existing:
                    continue
                ddl = str(CreateColumn(col).compile(dialect=engine.dialect))
                default = col.default
                if default is not None and default.is_scalar and default.arg is not None:
                    ddl += f" DEFAULT {_sql_default(default.arg)}"
                conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN {ddl}'))
                added.append(f"{table.name}.{col.name}")
    return added


def init_db(path: Path) -> list[str]:
    """Create/upgrade the schema; returns "table.column" names added to an existing DB."""
    global _engine, _sessionmaker
    if _engine is not None:
        _engine.dispose()
    _engine = create_engine(f"sqlite:///{path}")
    Base.metadata.create_all(_engine)
    added = ensure_columns(_engine)
    _sessionmaker = sessionmaker(_engine, expire_on_commit=False)
    return added


@contextmanager
def get_session() -> Iterator[Session]:
    if _sessionmaker is None:
        raise RuntimeError("init_db() has not been called")
    session = _sessionmaker()
    try:
        yield session
    finally:
        session.close()
