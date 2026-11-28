from datetime import datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from sweeparr import scan
from sweeparr.db import get_session
from sweeparr.domain import LocalMedia, Offer, Res, check_to_json, local_to_json, offer_to_json
from sweeparr.main import create_app
from sweeparr.models import Service, Title, Unit
from sweeparr.settings_store import SettingsStore

API = "/api/v1"


@pytest.fixture
def app(tmp_path):
    return create_app(tmp_path)


@pytest.fixture
def client(app):
    with TestClient(app, headers={"X-Sweeparr-Request": "1"}) as c:
        yield c


@pytest.fixture
def authed(client):
    r = client.post(f"{API}/auth/setup", json={"username": "owner", "password": "secret-pw"})
    assert r.status_code == 200
    return client


@pytest.fixture
def seed(client):
    """Insert a title+unit evaluated like a scan would; netflix and prime_video are subscribed."""
    with get_session() as s:
        for svc in s.scalars(select(Service)):
            svc.subscribed = svc.provider_id in ("netflix", "prime_video")
        s.commit()

    def _seed(
        name,
        *,
        kind="movie",
        year=2020,
        season=None,
        size=100,
        res=Res.HD,
        subs=None,
        managed=True,
        ended=False,
        title_id=None,
        presentation=Res.HD,
        service="netflix",
    ):
        seasons = None if season is None else {season}
        offers = [Offer(service, "FLATRATE", presentation, None, subs, "http://nf/x", seasons)]
        local = LocalMedia(res, False, size, None)
        with get_session() as s:
            if title_id is None:
                t = Title(
                    kind=kind,
                    name=name,
                    year=year,
                    ended=ended,
                    poster_url="http://p/x.jpg",
                    radarr_id=1 if managed and kind == "movie" else None,
                    sonarr_id=1 if managed and kind == "series" else None,
                )
                s.add(t)
                s.commit()
                title_id = t.id
            u = Unit(title_id=title_id, season=season)
            services = {x.provider_id: x for x in SettingsStore(s).services()}
            ev = scan.evaluate_unit(u, local, offers, services, season=season, managed=managed)
            u.size_bytes = size
            u.local_json = local_to_json(local)
            u.offers_json = [offer_to_json(o) for o in offers]
            u.verdict = ev.verdict.value
            u.checks_json = [check_to_json(c) for c in ev.checks]
            u.reason = ev.reason
            u.evaluated_at = datetime(2026, 1, 1)
            s.add(u)
            s.commit()
            return u.id

    return _seed
