"""Boards with clean public JSON APIs: SmartRecruiters, Greenhouse, Lever, Breezy, Oracle, UKG."""
from __future__ import annotations

import re

from .. import http
from ..models import Job, SourceError


def _wrap(name, fn):
    try:
        return fn()
    except SourceError:
        raise
    except Exception as e:  # noqa: BLE001
        raise SourceError(f"{name}: {e}") from e


# ---------- SmartRecruiters ----------
def smartrecruiters(cfg: dict, queries: list[str]) -> list[Job]:
    company = cfg["company"]

    def run():
        out, offset = [], 0
        while True:
            r = http.get(f"https://api.smartrecruiters.com/v1/companies/{company}/postings",
                         params={"limit": 100, "offset": offset})
            d = r.json()
            for p in d.get("content", []):
                loc = p.get("location") or {}
                out.append(Job(
                    employer=cfg["name"], title=p.get("name", ""),
                    url=f"https://jobs.smartrecruiters.com/{company}/{p.get('id')}",
                    location=", ".join(x for x in [loc.get("city"), loc.get("region"),
                                                   loc.get("country", "").upper()] if x),
                    posted=(p.get("releasedDate") or "")[:10], req_id=str(p.get("id")),
                    source="smartrecruiters",
                    extra={"detail": {"kind": "smartrecruiters",
                                      "api": "https://api.smartrecruiters.com/v1/companies/"
                                             f"{company}/postings/{p.get('id')}"}}))
            offset += 100
            if offset >= d.get("totalFound", 0):
                return out
    return _wrap(f"SmartRecruiters {company}", run)


# ---------- Greenhouse ----------
def greenhouse(cfg: dict, queries: list[str]) -> list[Job]:
    board = cfg["board"]

    def run():
        r = http.get(f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs")
        return [Job(employer=cfg["name"], title=j.get("title", ""), url=j.get("absolute_url", ""),
                    location=(j.get("location") or {}).get("name", ""),
                    posted=(j.get("updated_at") or "")[:10], req_id=str(j.get("id")),
                    source="greenhouse",
                    extra={"detail": {"kind": "greenhouse",
                                      "api": "https://boards-api.greenhouse.io/v1/boards/"
                                             f"{board}/jobs/{j.get('id')}"}})
                for j in r.json().get("jobs", [])]
    return _wrap(f"Greenhouse {board}", run)


# ---------- Lever ----------
def lever(cfg: dict, queries: list[str]) -> list[Job]:
    company = cfg["company"]

    def run():
        r = http.get(f"https://api.lever.co/v0/postings/{company}", params={"mode": "json"})
        return [Job(employer=cfg["name"], title=j.get("text", ""), url=j.get("hostedUrl", ""),
                    location=(j.get("categories") or {}).get("location", ""),
                    req_id=j.get("id", ""), source="lever")
                for j in r.json()]
    return _wrap(f"Lever {company}", run)


# ---------- Breezy HR ----------
def breezy(cfg: dict, queries: list[str]) -> list[Job]:
    company = cfg["company"]

    def run():
        r = http.get(f"https://{company}.breezy.hr/json")
        out = []
        for j in r.json():
            loc = j.get("location") or {}
            locname = loc.get("name") or ", ".join(
                x for x in [loc.get("city"), (loc.get("state") or {}).get("id")
                            if isinstance(loc.get("state"), dict) else loc.get("state")] if x)
            out.append(Job(employer=cfg["name"], title=j.get("name", ""), url=j.get("url", ""),
                           location=locname or "", posted=(j.get("published_date") or "")[:10],
                           req_id=j.get("id", ""), source="breezy"))
        return out
    return _wrap(f"Breezy {company}", run)


# ---------- Oracle Recruiting Cloud ----------
def oracle(cfg: dict, queries: list[str]) -> list[Job]:
    host = cfg["host"].replace("https://", "").strip("/")
    site = cfg["site"]
    lang = cfg.get("lang", "en")

    def run():
        out: dict[str, Job] = {}
        for q in queries:
            finder = (f"findReqs;siteNumber={site},facetsList=LOCATIONS,keyword=\"{q}\","
                      "limit=100,sortBy=POSTING_DATES_DESC")
            r = http.get(f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions",
                         params={"onlyData": "true", "expand": "requisitionList.secondaryLocations",
                                 "finder": finder},
                         headers={"Accept": "application/json"})
            for item in r.json().get("items", []):
                for j in item.get("requisitionList", []):
                    jid = str(j.get("Id"))
                    locs = [j.get("PrimaryLocation", "")] + [
                        s.get("Name", "") for s in (j.get("secondaryLocations") or [])]
                    out[jid] = Job(
                        employer=cfg["name"], title=j.get("Title", ""),
                        url=f"https://{host}/hcmUI/CandidateExperience/{lang}/sites/{site}/job/{jid}",
                        location=" | ".join(x for x in locs if x),
                        posted=j.get("PostedDate", ""), req_id=jid, source="oracle",
                        extra={"detail": {"kind": "oracle", "api": (
                            f"https://{host}/hcmRestApi/resources/latest/"
                            "recruitingCEJobRequisitionDetails?expand=all&onlyData=true"
                            f'&finder=ById;Id=%22{jid}%22,siteNumber={site}')}})
        return list(out.values())
    return _wrap(f"Oracle {host}/{site}", run)


# ---------- UKG / UltiPro ----------
def ultipro(cfg: dict, queries: list[str]) -> list[Job]:
    """UKG Pro Recruiting. Tries the board's old JSON endpoint, then reads the (redesigned)
    board page in a headless browser."""
    from .. import browser
    from .html_sources import CITY_ST
    tenant, board = cfg["tenant"], cfg["board"]
    host = cfg.get("host", "recruiting.ultipro.com")
    base = f"https://{host}/{tenant}/JobBoard/{board}"
    out: dict[str, Job] = {}
    body = {"opportunitySearch": {"Top": 200, "Skip": 0, "QueryString": "",
                                  "OrderBy": [{"Value": "postedDateDesc",
                                               "PropertyName": "PostedDate", "Ascending": False}],
                                  "Filters": []},
            "matchCriteria": {"PreferredJobs": [], "Educations": [], "LicenseAndCertifications": [],
                              "Skills": [], "hasNoLicenses": False, "SkippedSkills": []}}
    try:
        r = http.request_once("POST", f"{base}/JobBoardView/LoadSearchResults", json=body)
        if r.status_code == 200:
            for o in r.json().get("opportunities", []):
                oid = o.get("Id")
                locs = []
                for loc in o.get("Locations", []) or []:
                    a = loc.get("Address") or {}
                    st = (a.get("State") or {}).get("Code", "")
                    locs.append(", ".join(x for x in [a.get("City"), st] if x)
                                or loc.get("LocalizedDescription", ""))
                out[oid] = Job(employer=cfg["name"], title=o.get("Title", ""),
                               url=f"{base}/OpportunityDetail?opportunityId={oid}",
                               location=" | ".join(x for x in locs if x),
                               posted=(o.get("PostedDate") or "")[:10],
                               req_id=o.get("RequisitionNumber") or oid, source="ultipro")
    except Exception:
        pass
    if out:
        return list(out.values())
    if not browser.available():
        raise SourceError(f"UKG {tenant}: JSON endpoint gone and no browser installed")
    rows = browser.links(f"{base}/?q=&o=postedDateDesc", r"OpportunityDetail\?opportunityId=")
    for r in rows:
        oid = r["href"].split("opportunityId=")[1].split("&")[0]
        locs = [f"{m.group(1).strip()}, {m.group(2)}" for m in CITY_ST.finditer(r["ctx"])]
        req = re.search(r"Requisition #:\s*(\S+)", r["ctx"])
        out[oid] = Job(employer=cfg["name"], title=r["text"], url=r["href"].split("&")[0],
                       location=" | ".join(dict.fromkeys(locs)),
                       req_id=req.group(1) if req else oid, source="ultipro")
    if not out:
        raise SourceError(f"UKG {tenant}/{board}: board page showed no openings")
    return list(out.values())
