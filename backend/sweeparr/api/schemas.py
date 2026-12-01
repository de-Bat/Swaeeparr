import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator
from pydantic.alias_generators import to_camel

from sweeparr.settings_store import SettingsStore


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class GeneralSettings(CamelModel):
    scan_time: str = "03:30"
    cache_ttl_days: int = 7
    throttle_rate: float = 1.0
    add_exclusion: bool = False
    auth_method: Literal["forms", "none"] = "forms"
    local_bypass: bool = False
    allowed_hosts: list[str] = []
    subtitle_rule_enabled: bool = False
    subtitle_rule_days: int = 30

    @field_validator("allowed_hosts")
    @classmethod
    def _hosts(cls, v: list[str]) -> list[str]:
        return list(dict.fromkeys(h.strip().lower() for h in v if h.strip()))

    @field_validator("scan_time")
    @classmethod
    def _hhmm(cls, v: str) -> str:
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v):
            raise ValueError("scan time must be HH:MM")
        return v

    @field_validator("cache_ttl_days")
    @classmethod
    def _ttl(cls, v: int) -> int:
        if v < 0:
            raise ValueError("cache TTL must not be negative")
        return v

    @field_validator("subtitle_rule_days")
    @classmethod
    def _sub_days(cls, v: int) -> int:
        if not 1 <= v <= 3650:
            raise ValueError("subtitle rule days must be between 1 and 3650")
        return v

    @field_validator("throttle_rate")
    @classmethod
    def _rate(cls, v: float) -> float:
        if v <= 0:
            raise ValueError("throttle rate must be positive")
        return v


_KEYS = {
    "scan_time": "general.scan_time",
    "cache_ttl_days": "general.cache_ttl_days",
    "throttle_rate": "general.throttle_rate",
    "add_exclusion": "general.add_exclusion",
    "auth_method": "auth.method",
    "local_bypass": "auth.local_bypass",
    "allowed_hosts": "auth.allowed_hosts",
    "subtitle_rule_enabled": "rules.subtitle_enabled",
    "subtitle_rule_days": "rules.subtitle_days",
}


def load_general(store: SettingsStore) -> GeneralSettings:
    defaults = GeneralSettings()
    values = {f: store.get(k, getattr(defaults, f)) for f, k in _KEYS.items()}
    return GeneralSettings(**values)


def save_general(store: SettingsStore, general: GeneralSettings) -> None:
    for field, key in _KEYS.items():
        store.put(key, getattr(general, field))
