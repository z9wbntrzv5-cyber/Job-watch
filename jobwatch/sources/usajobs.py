"""USAJobs official API (free key: https://developer.usajobs.gov/APIRequest/Index)."""
from __future__ import annotations

import os

from .. import http
from ..models import Job, SourceError


class Skipped(Exception):
    pass


def usajobs(cfg: dict, queries: list[str]) -> list[Job]:
    key, email = os.environ.get("USAJOBS_API_KEY"), os.environ.get("USAJOBS_EMAIL")
    if not key or not email:
        raise Skipped("USAJOBS_API_KEY / USAJOBS_EMAIL secrets not set")
    out: dict[str, Job] = {}
    for kw in cfg.get("keywords", []):
        try:
            r = http.get("https://data.usajobs.gov/api/search",
                         params={"Keyword": kw, "ResultsPerPage": 250},
                         headers={"Host": "data.usajobs.gov", "User-Agent": email,
                                  "Authorization-Key": key})
        except Exception as e:  # noqa: BLE001
            raise SourceError(f"USAJobs: {e}") from e
        items = r.json().get("SearchResult", {}).get("SearchResultItems", [])
        for it in items:
            d = it.get("MatchedObjectDescriptor", {})
            locs = d.get("PositionLocation") or []
            loc = " | ".join(
                f"{x.get('CityName', '').split(',')[0]}, {x.get('CountrySubDivisionCode', '')}"
                for x in locs[:6]) or d.get("PositionLocationDisplay", "")
            pid = d.get("PositionID") or it.get("MatchedObjectId")
            rem = (d.get("PositionRemuneration") or [{}])[0]
            per = {"PH": "per hour", "PA": "per year", "PM": "per month"}.get(
                rem.get("RateIntervalCode", ""), "")
            pay_text = (f"Pay: ${float(rem['MinimumRange']):,.2f} to "
                        f"${float(rem['MaximumRange']):,.2f} {per}"
                        if rem.get("MinimumRange") and rem.get("MaximumRange") else "")
            out[pid] = Job(employer=d.get("OrganizationName", "Federal"),
                           title=d.get("PositionTitle", ""), url=d.get("PositionURI", ""),
                           location=loc, posted=(d.get("PublicationStartDate") or "")[:10],
                           req_id=pid, source="usajobs",
                           extra={"detail": {"kind": "text", "text": " ".join(filter(None, [
                               pay_text, d.get("QualificationSummary", ""),
                               " ".join((d.get("UserArea") or {}).get("Details", {})
                                        .get("MajorDuties", []) or [])]))}})
    return list(out.values())
