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
