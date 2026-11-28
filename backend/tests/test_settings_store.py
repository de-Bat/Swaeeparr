import pytest
from sqlalchemy import select

from sweeparr.db import get_session, init_db
from sweeparr.models import Service
from sweeparr.settings_store import SettingsStore, seed_services

NAMES = ["Netflix", "Disney+", "Apple TV+", "Prime Video", "HBO Max", "yes+", "HOT"]


@pytest.fixture
def session(tmp_path):
    init_db(tmp_path / "test.db")
    with get_session() as s:
        yield s


def test_seed_creates_seven_services(session):
    seed_services(session)
    rows = session.scalars(select(Service)).all()
    assert sorted(r.name for r in rows) == sorted(NAMES)
    assert not any(r.subscribed for r in rows)


def test_seed_is_idempotent(session):
    seed_services(session)
    svc = session.get(Service, "netflix")
    svc.subscribed = True
    session.commit()
    seed_services(session)
    rows = session.scalars(select(Service)).all()
    assert len(rows) == 7
    assert session.get(Service, "netflix").subscribed is True


def test_seed_defaults(session):
    seed_services(session)
    by_id = {s.provider_id: s for s in SettingsStore(session).services()}
    assert by_id["netflix"].uhd_implies_hdr is True
    assert by_id["netflix"].hebrew_default == "yes"
    assert by_id["prime_video"].uhd_implies_hdr is False
    assert by_id["prime_video"].hebrew_default == "usually"
    assert by_id["hbo_max"].hebrew_default == "usually"
    assert by_id["hot"].hebrew_default == "yes"


def test_connection_roundtrip(session):
    store = SettingsStore(session)
    assert store.connection("jellyfin") is None
    store.put("jellyfin", {"url": "http://jf:8096", "api_key": "k"})
    conn = store.connection("jellyfin")
    assert conn.url == "http://jf:8096"
    assert conn.api_key == "k"


def test_get_default_and_overwrite(session):
    store = SettingsStore(session)
    assert store.get("country", "IL") == "IL"
    store.put("country", "US")
    store.put("country", "IL")
    assert store.get("country") == "IL"
