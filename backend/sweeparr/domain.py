from dataclasses import dataclass
from enum import Enum, IntEnum
from typing import Literal


@dataclass
class Connection:
    url: str | None
    api_key: str | None


@dataclass
class ServiceSettings:
    provider_id: str
    name: str
    subscribed: bool
    hebrew_default: Literal["yes", "usually", "unknown"]
    uhd_implies_hdr: bool
    show_badge: bool = False


class Res(IntEnum):
    SD = 0
    HD = 1
    UHD = 2


class Confidence(str, Enum):
    VERIFIED = "verified"
    ASSUMED = "assumed"
    UNKNOWN = "unknown"
    FAIL = "fail"


class Verdict(str, Enum):
    REMOVE = "remove"
    LIKELY = "likely_remove"
    KEEP = "keep"
    NOT_CANDIDATE = "not_candidate"


@dataclass
class LocalMedia:
    res: Res
    hdr: bool
    size_bytes: int
    local_hebrew_subs: bool | None
    audio_langs: list[str] | None = None


@dataclass
class CopyInfo:
    """One physical copy (Jellyfin MediaSource) of a movie. In-memory only."""

    item_id: str
    path: str
    res: Res | None  # None: Jellyfin reported no video width
    hdr: bool
    hebrew_subs: bool
    size_bytes: int


@dataclass
class Offer:
    service_id: str
    monetization: str
    presentation: Res | None
    hdr: bool | None
    subtitle_langs: list[str] | None
    url: str | None
    seasons: set[int] | None


@dataclass
class Check:
    name: Literal["availability", "quality", "hdr", "subtitles", "season", "managed"]
    confidence: Confidence
    reason: str


@dataclass
class Evaluation:
    verdict: Verdict
    offer: Offer | None
    checks: list[Check]
    reason: str


def offer_to_json(o: Offer) -> dict:
    return {
        "service_id": o.service_id,
        "monetization": o.monetization,
        "presentation": None if o.presentation is None else int(o.presentation),
        "hdr": o.hdr,
        "subtitle_langs": None if o.subtitle_langs is None else list(o.subtitle_langs),
        "url": o.url,
        "seasons": None if o.seasons is None else sorted(o.seasons),
    }


def offer_from_json(d: dict) -> Offer:
    return Offer(
        service_id=d["service_id"],
        monetization=d["monetization"],
        presentation=None if d["presentation"] is None else Res(d["presentation"]),
        hdr=d["hdr"],
        subtitle_langs=None if d["subtitle_langs"] is None else list(d["subtitle_langs"]),
        url=d["url"],
        seasons=None if d["seasons"] is None else set(d["seasons"]),
    )


def local_to_json(m: LocalMedia) -> dict:
    return {
        "res": int(m.res),
        "hdr": m.hdr,
        "size_bytes": m.size_bytes,
        "local_hebrew_subs": m.local_hebrew_subs,
        "audio_langs": None if m.audio_langs is None else list(m.audio_langs),
    }


def local_from_json(d: dict) -> LocalMedia:
    return LocalMedia(
        res=Res(d["res"]),
        hdr=d["hdr"],
        size_bytes=d["size_bytes"],
        local_hebrew_subs=d["local_hebrew_subs"],
        audio_langs=d.get("audio_langs"),
    )


def check_to_json(c: Check) -> dict:
    return {"name": c.name, "confidence": c.confidence.value, "reason": c.reason}


def check_from_json(d: dict) -> Check:
    return Check(d["name"], Confidence(d["confidence"]), d["reason"])
