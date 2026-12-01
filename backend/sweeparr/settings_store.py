from collections.abc import Iterable
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from sweeparr.domain import Connection, ServiceSettings
from sweeparr.models import Service, Setting

# (provider_id, name, hebrew_default, uhd_implies_hdr)
SEED_SERVICES = [
    ("netflix", "Netflix", "yes", True),
    ("disney_plus", "Disney+", "yes", True),
    ("apple_tv_plus", "Apple TV+", "yes", True),
    ("prime_video", "Prime Video", "usually", False),
    ("hbo_max", "HBO Max", "usually", False),
    ("yes_plus", "yes+", "yes", False),
    ("hot", "HOT", "yes", False),
]
SEED_BADGES = {"netflix", "disney_plus", "apple_tv_plus"}


def seed_services(session: Session, added_columns: Iterable[str] = ()) -> None:
    """Seed missing services; on an upgrade that just added service.show_badge, set badge defaults."""
    if "service.show_badge" in added_columns:
        for row in session.scalars(select(Service).where(Service.provider_id.in_(SEED_BADGES))):
            row.show_badge = True
    existing = set(session.scalars(select(Service.provider_id)))
    for pid, name, hebrew, uhd in SEED_SERVICES:
        if pid not in existing:
            session.add(
                Service(
                    provider_id=pid,
                    name=name,
                    subscribed=False,
                    hebrew_default=hebrew,
                    uhd_implies_hdr=uhd,
                    show_badge=pid in SEED_BADGES,
                )
            )
    session.commit()


class SettingsStore:
    def __init__(self, session: Session):
        self.session = session

    def get(self, key: str, default: Any = None) -> Any:
        row = self.session.get(Setting, key)
        return default if row is None else row.value

    def put(self, key: str, value: Any) -> None:
        row = self.session.get(Setting, key)
        if row is None:
            self.session.add(Setting(key=key, value=value))
        else:
            row.value = value
        self.session.commit()

    def connection(self, name: str) -> Connection | None:
        value = self.get(name)
        if not isinstance(value, dict):
            return None
        return Connection(url=value.get("url"), api_key=value.get("api_key"))

    def services(self) -> list[ServiceSettings]:
        rows = self.session.scalars(select(Service).order_by(Service.name)).all()
        return [
            ServiceSettings(
                provider_id=r.provider_id,
                name=r.name,
                subscribed=r.subscribed,
                hebrew_default=r.hebrew_default,  # type: ignore[arg-type]
                uhd_implies_hdr=r.uhd_implies_hdr,
                show_badge=r.show_badge,
            )
            for r in rows
        ]
