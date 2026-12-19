from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, field


@dataclass
class Job:
    employer: str
    title: str
    url: str
    location: str = ""
    posted: str = ""          # whatever the board says ("Posted 2 Days Ago", "2026-12-01")
    req_id: str = ""
    source: str = ""          # adapter type
    extra: dict = field(default_factory=dict)

    @property
    def id(self) -> str:
        key = f"{self.employer}|{self.req_id or self.url}".lower()
        return hashlib.sha1(key.encode()).hexdigest()[:16]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["id"] = self.id
        return d


class SourceError(Exception):
    """Raised by an adapter when a board can't be read."""
