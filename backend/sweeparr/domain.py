from dataclasses import dataclass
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
