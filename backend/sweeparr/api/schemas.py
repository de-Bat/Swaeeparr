import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator
from pydantic.alias_generators import to_camel

from sweeparr.settings_store import SettingsStore


class CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


def _norm_prefix(v: str) -> str:
    """Forward slashes, no trailing slash; a bare root stays "/"."""
    v = v.strip().replace("\\", "/")
    return v.rstrip("/") or ("/" if v.startswith("/") else "")


class PathMapping(CamelModel):
    """Jellyfin path prefix -> the same folder as mounted inside Sweeparr."""

    jellyfin_prefix: str
    local_prefix: str

    @field_validator("jellyfin_prefix", "local_prefix")
    @classmethod
    def _prefix(cls, v: str) -> str:
        return _norm_prefix(v)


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
    media_path_mappings: list[PathMapping] = []

    @field_validator("media_path_mappings")
    @classmethod
    def _mappings(cls, v: list[PathMapping]) -> list[PathMapping]:
        return [m for m in v if m.jellyfin_prefix and m.local_prefix]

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
    "media_path_mappings": "media.path_mappings",
}


def load_general(store: SettingsStore) -> GeneralSettings:
    defaults = GeneralSettings()
    values = {f: store.get(k, getattr(defaults, f)) for f, k in _KEYS.items()}
    return GeneralSettings(**values)


def save_general(store: SettingsStore, general: GeneralSettings) -> None:
    for field, key in _KEYS.items():
        value = getattr(general, field)
        if field == "media_path_mappings":
            value = [m.model_dump() for m in value]
        store.put(key, value)
