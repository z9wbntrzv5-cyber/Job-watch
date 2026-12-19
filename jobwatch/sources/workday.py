"""Workday (*.myworkdayjobs.com) via the public JSON endpoint the career site itself uses."""
from __future__ import annotations

import re

from .. import http
from ..models import Job, SourceError

PAGE = 20
MAX_PER_QUERY = 200


def _detail_locations(host: str, tenant: str, site: str, path: str) -> str:
    try:
        r = http.get(f"https://{host}/wday/cxs/{tenant}/{site}{path}",
                     headers={"Accept": "application/json"})
        info = r.json().get("jobPostingInfo", {})
        locs = [info.get("location", "")] + list(info.get("additionalLocations", []) or [])
        return " | ".join(x for x in locs if x)
    except Exception:
        return ""


def fetch(cfg: dict, queries: list[str]) -> list[Job]:
    host = cfg["host"].replace("https://", "").strip("/")
    site = cfg["site"]
    tenant = cfg.get("tenant") or host.split(".")[0]
    api = f"https://{host}/wday/cxs/{tenant}/{site}/jobs"
    jobs: dict[str, Job] = {}
    any_ok = False
    for q in queries:
        offset, total = 0, None
        while offset < MAX_PER_QUERY:
            try:
                r = http.post(api, json={"appliedFacets": {}, "limit": PAGE, "offset": offset,
                                         "searchText": q},
                              headers={"Accept": "application/json",
                                       "Content-Type": "application/json"})
            except Exception as e:  # noqa: BLE001
                if not any_ok and offset == 0:
                    raise SourceError(f"Workday {host}/{site}: {e}") from e
                break
            any_ok = True
            data = r.json()
            if total is None:
                total = data.get("total") or 0
            postings = data.get("jobPostings") or []
            for p in postings:
                path = p.get("externalPath", "")
                if not path or path in jobs:
                    continue
                loc = p.get("locationsText", "") or ""
                if re.match(r"^\d+ Locations?$", loc.strip()):
                    loc = _detail_locations(host, tenant, site, path) or loc
                bullets = p.get("bulletFields") or []
                jobs[path] = Job(
                    employer=cfg["name"], title=p.get("title", "").strip(),
                    url=f"https://{host}/en-US/{site}{path}",
                    location=loc, posted=p.get("postedOn", ""),
                    req_id=bullets[0] if bullets else path, source="workday",
                )
            offset += PAGE
            if not postings or offset >= (total or 0):
                break
    return list(jobs.values())
