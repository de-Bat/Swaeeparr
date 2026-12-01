import sqlite3

from sqlalchemy import select

from sweeparr.db import get_session, init_db
from sweeparr.models import History, Service, Unit
from sweeparr.settings_store import seed_services


def _make_v1(path):
    con = sqlite3.connect(path)
    con.executescript(
        """
        CREATE TABLE service (
            provider_id VARCHAR PRIMARY KEY, name VARCHAR NOT NULL,
            subscribed BOOLEAN NOT NULL, hebrew_default VARCHAR NOT NULL,
            uhd_implies_hdr BOOLEAN NOT NULL, jw_provider_id INTEGER, tmdb_provider_id INTEGER);
        CREATE TABLE unit (
            id INTEGER PRIMARY KEY, title_id INTEGER NOT NULL, season INTEGER,
            size_bytes INTEGER NOT NULL, local_json JSON, offers_json JSON, verdict VARCHAR,
            checks_json JSON, reason VARCHAR, evaluated_at DATETIME,
            user_confirmed BOOLEAN NOT NULL, never_suggest BOOLEAN NOT NULL,
            confirmed_assumed_json JSON);
        CREATE TABLE history (
            id INTEGER PRIMARY KEY, at DATETIME NOT NULL, title_name VARCHAR NOT NULL,
            season INTEGER, size_bytes INTEGER NOT NULL, service_name VARCHAR,
            actions_json JSON, warnings_json JSON);
        INSERT INTO service VALUES ('netflix','Netflix',1,'yes',1,NULL,NULL);
        INSERT INTO unit (id,title_id,size_bytes,user_confirmed,never_suggest) VALUES (1,1,0,0,0);
        INSERT INTO history (id,at,title_name,size_bytes) VALUES (1,'2026-01-01 00:00:00','X',5);
        """
    )
    con.commit()
    con.close()


def test_v1_database_upgrades_in_place(tmp_path):
    db = tmp_path / "s.db"
    _make_v1(db)
    added = init_db(db)
    assert "service.show_badge" in added
    with get_session() as s:
        assert s.get(Service, "netflix").show_badge is False
        h = s.scalars(select(History)).one()
        assert h.source == "sweeparr" and h.kind == "delete"
        assert s.scalars(select(Unit)).one().rules_json is None


def test_upgrade_seeds_badges_for_existing_rows(tmp_path):
    db = tmp_path / "s.db"
    _make_v1(db)
    added = init_db(db)
    with get_session() as s:
        seed_services(s, added)
        assert s.get(Service, "netflix").show_badge is True
        assert s.get(Service, "hot").show_badge is False


def test_ensure_columns_is_idempotent(tmp_path):
    db = tmp_path / "s.db"
    init_db(db)
    assert init_db(db) == []


def test_seed_sets_badge_defaults(tmp_path):
    init_db(tmp_path / "s.db")
    with get_session() as s:
        seed_services(s)
        rows = {r.provider_id: r.show_badge for r in s.scalars(select(Service))}
    assert rows["netflix"] and rows["disney_plus"] and rows["apple_tv_plus"]
    assert not rows["prime_video"] and not rows["hot"]


def test_seed_does_not_reset_user_badge_choice(tmp_path):
    init_db(tmp_path / "s.db")
    with get_session() as s:
        seed_services(s)
        s.get(Service, "netflix").show_badge = False
        s.commit()
        seed_services(s)
        assert s.get(Service, "netflix").show_badge is False


def test_copy_table_exists(tmp_path):
    from sweeparr.models import Copy

    init_db(tmp_path / "s.db")
    with get_session() as s:
        s.add(Copy(title_id=1, jellyfin_item_id="j", path="/p", res=1080, hdr=False,
                   hebrew_subs=False, size_bytes=1, tracked=False, keep=True, keep_by_user=False))
        s.commit()
        assert s.scalars(select(Copy)).one().res == 1080
