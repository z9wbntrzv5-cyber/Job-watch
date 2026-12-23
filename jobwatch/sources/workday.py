"""Workday (*.myworkdayjobs.com).

First tries the JSON endpoint the career site itself uses. Workday often turns away plain HTTP
clients from cloud servers (HTTP 429/403); then the page is opened in a headless browser and the
same JSON is read from inside it."""
from __future__ import annotations

import re
from urllib.parse import quote

from .. import browser, http
from ..models import Job, SourceError

PAGE = 20
MAX_PER_QUERY = 200
BLOCKED = {401, 403, 405, 429, 503}


class Blocked(Exception):
    pass


def _parts(cfg):
    host = cfg["host"].replace("https://", "").strip("/")
    site = cfg["site"]
    tenant = cfg.get("tenant") or host.split(".")[0]
    origin = cfg.get("origin") or f"https://{host}"      # origin override is for tests
    return origin, site, tenant, f"{origin}/wday/cxs/{tenant}/{site}/jobs"


def _body(q, offset):
    return {"appliedFacets": {}, "limit": PAGE, "offset": offset, "searchText": q}


def _add(jobs: dict, cfg, host, site, postings, detail=None, tenant=None):
    for p in postings or []:
        path = p.get("externalPath", "")
        if not path or path in jobs:
            continue
        loc = p.get("locationsText", "") or ""
        if detail and re.match(r"^\d+ Locations?$", loc.strip()):
            loc = detail(path) or loc
        bullets = p.get("bulletFields") or []
        jobs[path] = Job(employer=cfg["name"], title=p.get("title", "").strip(),
                         url=f"{host}/en-US/{site}{path}", location=loc,
                         posted=p.get("postedOn", ""), req_id=bullets[0] if bullets else path,
                         source="workday",
                         extra={"detail": {"kind": "workday",
                                           "api": f"{host}/wday/cxs/{tenant or cfg.get('tenant') or host.split('//')[-1].split('.')[0]}/{site}{path}"}})


def _locs_from_info(data) -> str:
    info = (data or {}).get("jobPostingInfo", {})
    locs = [info.get("location", "")] + list(info.get("additionalLocations", []) or [])
    return " | ".join(x for x in locs if x)


# ---------- plain HTTP ----------
def _via_http(cfg, queries) -> list[Job]:
    host, site, tenant, api = _parts(cfg)
    hdr = {"Accept": "application/json", "Content-Type": "application/json",
           "Origin": host, "Referer": f"{host}/en-US/{site}"}

    def detail(path):
        r = http.request_once("GET", f"{host}/wday/cxs/{tenant}/{site}{path}",
                              headers={"Accept": "application/json"})
        return _locs_from_info(r.json()) if r.status_code == 200 else ""

    jobs: dict[str, Job] = {}
    for q in queries:
        offset, total = 0, None
        while offset < MAX_PER_QUERY:
            r = http.request_once("POST", api, json=_body(q, offset), headers=hdr)
            if r.status_code in BLOCKED:
                raise Blocked(f"HTTP {r.status_code}")
            if r.status_code != 200:
                raise SourceError(f"Workday {host}/{site}: HTTP {r.status_code}")
            data = r.json()
            total = data.get("total") if total is None else total
            postings = data.get("jobPostings") or []
            _add(jobs, cfg, host, site, postings, detail, tenant)
            offset += PAGE
            if not postings or offset >= (total or 0):
                break
    return list(jobs.values())


# ---------- headless browser ----------
def _via_browser(cfg, queries) -> list[Job]:
    host, site, tenant, api = _parts(cfg)
    jobs: dict[str, Job] = {}

    def detail(path):
        st, d = browser.fetch_json(f"{host}/wday/cxs/{tenant}/{site}{path}", "GET")
        return _locs_from_info(d) if st == 200 else ""

    got_any = False
    for q in queries:
        url = f"{host}/en-US/{site}?q={quote(q)}"
        bodies = browser.goto_capture(
            url, lambda u, m: m == "POST" and "/wday/cxs/" in u and u.split("?")[0].endswith("/jobs"))
        data = next((b for b in bodies if isinstance(b, dict) and "jobPostings" in b), None)
        if data is None:
            # last resort: read the result links off the page
            for r in browser.links(url, r"/job/", more_button=None):
                path = "/job/" + r["href"].split("/job/", 1)[1].split("?")[0]
                if path not in jobs:
                    m = re.search(r"locations\s+(.+?)\s+posted on", r["ctx"], re.I)
                    jobs[path] = Job(employer=cfg["name"], title=r["text"],
                                     url=f"{host}/en-US/{site}{path}",
                                     location=m.group(1) if m else "", req_id=path,
                                     source="workday")
                    got_any = True
            continue
        got_any = True
        total = data.get("total") or 0
        _add(jobs, cfg, host, site, data.get("jobPostings"), detail, tenant)
        offset = PAGE
        while offset < min(total, MAX_PER_QUERY):
            st, d = browser.fetch_json(api, "POST", _body(q, offset))
            if st != 200 or not d:
                break
            _add(jobs, cfg, host, site, d.get("jobPostings"), detail, tenant)
            offset += PAGE
    if not got_any:
        raise SourceError(f"Workday {host}/{site}: page loaded but no job list was found")
    return list(jobs.values())


def fetch(cfg: dict, queries: list[str]) -> list[Job]:
    try:
        return _via_http(cfg, queries)
    except (Blocked, ValueError) as e:
        if not browser.available():
            raise SourceError(f"Workday {cfg['host']}: blocked ({e}) and no browser installed")
        return _via_browser(cfg, queries)
    except SourceError:
        raise
    except Exception as e:  # noqa: BLE001  (connection errors etc.)
        if browser.available():
            return _via_browser(cfg, queries)
        raise SourceError(f"Workday {cfg['host']}: {e}") from e
