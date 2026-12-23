"""Career sites that are read from their HTML: SuccessFactors, Radancy, iCIMS, NEOGOV, co-op board,
plus a generic reader and a JSON-LD helper used to fill in missing locations."""
from __future__ import annotations

import json
import re
from urllib.parse import quote, quote_plus, urljoin, urlparse

from bs4 import BeautifulSoup

from .. import http
from ..models import Job, SourceError

US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
    "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia",
    "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
}
CITY_ST = re.compile(r"\b([A-Z][A-Za-z.' -]{1,40}),\s*(" + "|".join(US_STATES) + r")\b")


def _soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "html.parser")


def _text(el) -> str:
    return re.sub(r"\s+", " ", el.get_text(" ", strip=True)) if el else ""


def _container(a):
    """Nearest ancestor that looks like one search-result row."""
    for parent in a.parents:
        if parent.name in ("tr", "li", "article"):
            return parent
        cls = " ".join(parent.get("class", []))
        if parent.name == "div" and re.search(r"job|result|item|row|card|tile|posting", cls, re.I):
            return parent
    return a.parent


def _find_location(container) -> str:
    if container is None:
        return ""
    el = container.find(attrs={"class": re.compile(r"location", re.I)}) or \
        container.find(attrs={"id": re.compile(r"location", re.I)})
    if el:
        t = _text(el)
        t = re.sub(r"^(location|locations)\s*:?\s*", "", t, flags=re.I)
        if t:
            return t
    m = CITY_ST.search(_text(container))
    return f"{m.group(1).strip()}, {m.group(2)}" if m else ""


# ---------- JSON-LD JobPosting ----------
def jsonld_jobs(html: str) -> list[dict]:
    out = []
    for s in _soup(html).find_all("script", type="application/ld+json"):
        try:
            data = json.loads(s.string or "")
        except Exception:
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            d = stack.pop()
            if isinstance(d, dict):
                if "@graph" in d:
                    stack.extend(d["@graph"])
                t = d.get("@type")
                if t == "JobPosting" or (isinstance(t, list) and "JobPosting" in t):
                    out.append(d)
            elif isinstance(d, list):
                stack.extend(d)
    return out


def jsonld_location(posting: dict) -> str:
    locs = posting.get("jobLocation") or []
    if isinstance(locs, dict):
        locs = [locs]
    parts = []
    for loc in locs:
        a = (loc or {}).get("address") or {}
        if isinstance(a, str):
            parts.append(a)
            continue
        country = a.get("addressCountry")
        if isinstance(country, dict):
            country = country.get("name")
        parts.append(", ".join(x for x in [a.get("addressLocality"), a.get("addressRegion"),
                                           country] if x))
    return " | ".join(p for p in parts if p)


def enrich_from_detail(job: Job) -> None:
    """Fill location/employer/date from the job's own page when the list view lacked them."""
    try:
        html = http.get(job.url).text
    except Exception:
        return
    postings = jsonld_jobs(html)
    if postings:
        p = postings[0]
        job.location = job.location or jsonld_location(p)
        job.posted = job.posted or (p.get("datePosted") or "")[:10]
        org = p.get("hiringOrganization")
        if isinstance(org, dict) and org.get("name") and job.extra.get("employer_from_detail"):
            job.employer = org["name"]
    if not job.location:
        m = CITY_ST.search(_text(_soup(html).body or _soup(html)))
        if m:
            job.location = f"{m.group(1).strip()}, {m.group(2)}"


# ---------- SAP SuccessFactors (RMK career sites) ----------
SF_ID = re.compile(r"/job/[^?#]*?/(\d{5,})/?")


def successfactors(cfg: dict, queries: list[str]) -> list[Job]:
    base = cfg["base"].rstrip("/")
    out: dict[str, Job] = {}
    errors = []
    for q in queries:
        for start in range(0, 200, 25):
            url = (f"{base}/search/?q={quote_plus(q)}&sortColumn=referencedate"
                   f"&sortDirection=desc&startrow={start}")
            try:
                html = http.get(url).text
            except Exception as e:  # noqa: BLE001
                errors.append(str(e))
                break
            soup = _soup(html)
            links = soup.select("a.jobTitle-link") or [
                a for a in soup.find_all("a", href=True) if SF_ID.search(a["href"])]
            new = 0
            for a in links:
                href = urljoin(base + "/", a.get("href", ""))
                m = SF_ID.search(href)
                if not m or m.group(1) in out:
                    continue
                c = _container(a)
                date_el = c.find(attrs={"class": re.compile(r"jobDate|date", re.I)}) if c else None
                out[m.group(1)] = Job(employer=cfg["name"], title=_text(a), url=href,
                                      location=_find_location(c), posted=_text(date_el),
                                      req_id=m.group(1), source="successfactors")
                new += 1
            if new == 0:
                break
    if not out:
        out.update({j.req_id: j for j in _successfactors_rss(cfg, queries)})
    if not out and errors:
        raise SourceError(f"SuccessFactors {base}: {errors[0]}")
    return list(out.values())


def _successfactors_rss(cfg: dict, queries: list[str]) -> list[Job]:
    base = cfg["base"].rstrip("/")
    jobs = []
    for q in queries:
        try:
            xml = http.get(f"{base}/services/rss/job/?locale=en_US&keywords=({quote(q)})").text
        except Exception:
            continue
        soup = BeautifulSoup(xml, "html.parser")
        for item in soup.find_all("item"):
            title = _text(item.find("title"))
            link = _text(item.find("link")) or (item.find("guid").text if item.find("guid") else "")
            m = SF_ID.search(link)
            loc = ""
            lm = re.search(r"\(([^()]*)\)\s*$", title)
            if lm:
                loc, title = lm.group(1), title[: lm.start()].strip()
            jobs.append(Job(employer=cfg["name"], title=title, url=link, location=loc,
                            posted=_text(item.find("pubdate"))[:16],
                            req_id=m.group(1) if m else link, source="successfactors"))
    return jobs


# ---------- Radancy / TalentBrew (URLs like /city-st/title/GUID/job) ----------
RADANCY_LINK = re.compile(r"^/([a-z0-9-]+)/([a-z0-9-]+)/([0-9A-Fa-f]{16,}|\d{5,})/job/?$")


def _slug_location(slug: str) -> str:
    parts = slug.split("-")
    if len(parts) >= 2 and parts[-1].upper() in US_STATES:
        return " ".join(p.capitalize() for p in parts[:-1]) + ", " + parts[-1].upper()
    return ""


def radancy(cfg: dict, queries: list[str]) -> list[Job]:
    base = cfg["base"].rstrip("/")
    out: dict[str, Job] = {}
    err = None
    for q in queries:
        for page in range(1, 6):
            url = f"{base}/search-jobs/{quote(q)}" + (f"?p={page}" if page > 1 else "")
            try:
                html = http.get(url).text
            except Exception as e:  # noqa: BLE001
                err = err or e
                break
            new = 0
            for a in _soup(html).find_all("a", href=True):
                path = urlparse(urljoin(base + "/", a["href"])).path
                m = RADANCY_LINK.match(path)
                if not m or m.group(3) in out:
                    continue
                title_el = a.find(["h2", "h3", "h4"])
                title = _text(title_el) or _text(a)
                loc_el = a.find(attrs={"class": re.compile("location", re.I)})
                loc = _text(loc_el) or _find_location(_container(a)) or _slug_location(m.group(1))
                out[m.group(3)] = Job(employer=cfg["name"], title=title, url=base + path,
                                      location=loc, req_id=m.group(3), source="radancy")
                new += 1
            if new == 0:
                break
    if not out and err:
        raise SourceError(f"Radancy {base}: {err}")
    return list(out.values())


# ---------- iCIMS ----------
ICIMS_LINK = re.compile(r"/jobs/(\d+)/")
ICIMS_LOC = re.compile(r"\bUS(?:A)?-([A-Z]{2})-([A-Za-z .'-]+)")


def icims(cfg: dict, queries: list[str]) -> list[Job]:
    host = cfg["host"].replace("https://", "").strip("/")
    out: dict[str, Job] = {}
    err = None
    for q in queries:
        for pr in range(0, 5):
            url = (f"https://{host}/jobs/search?ss=1&searchKeyword={quote_plus(q)}"
                   f"&in_iframe=1&pr={pr}")
            try:
                html = http.get(url).text
            except Exception as e:  # noqa: BLE001
                err = err or e
                break
            new = 0
            for a in _soup(html).find_all("a", href=True):
                m = ICIMS_LINK.search(a["href"])
                if not m or m.group(1) in out or "/jobs/intro" in a["href"]:
                    continue
                title = _text(a.find(["h2", "h3"])) or a.get("title") or _text(a)
                title = re.sub(r"^\s*(Job Title|Title)\s*", "", title)
                if len(title) < 4:
                    continue
                c = _container(a)
                lm = ICIMS_LOC.search(_text(c))
                loc = f"{lm.group(2).strip()}, {lm.group(1)}" if lm else _find_location(c)
                out[m.group(1)] = Job(employer=cfg["name"], title=title,
                                      url=urljoin(f"https://{host}/", a["href"].split("?")[0]),
                                      location=loc, req_id=m.group(1), source="icims")
                new += 1
            if new == 0:
                break
    if not out:
        from .. import browser
        if browser.available():
            for q in queries[:2]:
                url = f"https://{host}/jobs/search?ss=1&searchKeyword={quote_plus(q)}&in_iframe=1"
                for r in browser.links(url, r"/jobs/\d+/", more_button=None):
                    m = ICIMS_LINK.search(r["href"])
                    if m and m.group(1) not in out and "/jobs/intro" not in r["href"]:
                        lm = ICIMS_LOC.search(r["ctx"])
                        cm = CITY_ST.search(r["ctx"])
                        loc = (f"{lm.group(2).strip()}, {lm.group(1)}" if lm else
                               f"{cm.group(1).strip()}, {cm.group(2)}" if cm else "")
                        out[m.group(1)] = Job(employer=cfg["name"],
                                              title=re.sub(r"^\s*(Job Title|Title)\s*", "",
                                                           r["text"]),
                                              url=r["href"].split("?")[0], location=loc,
                                              req_id=m.group(1), source="icims")
    if not out and err:
        raise SourceError(f"iCIMS {host}: {err}")
    return list(out.values())


# ---------- NEOGOV / governmentjobs.com ----------
def governmentjobs(cfg: dict, queries: list[str]) -> list[Job]:
    agency = cfg["agency"]
    out: dict[str, Job] = {}
    err = None
    pat = re.compile(rf"/careers/{re.escape(agency)}/jobs/(\d+)", re.I)
    for q in queries:
        for url, hdr in (
            (f"https://www.governmentjobs.com/careers/home/index?agency={agency}"
             f"&keywords={quote_plus(q)}&page=1", {"X-Requested-With": "XMLHttpRequest"}),
            (f"https://www.governmentjobs.com/careers/{agency}?keywords={quote_plus(q)}", {}),
        ):
            try:
                html = http.get(url, headers=hdr).text
            except Exception as e:  # noqa: BLE001
                err = err or e
                continue
            for a in _soup(html).find_all("a", href=True):
                m = pat.search(a["href"])
                if not m or m.group(1) in out or "newprint" in a["href"]:
                    continue
                title = _text(a)
                if len(title) < 4:
                    continue
                out[m.group(1)] = Job(employer=cfg["name"], title=title,
                                      url=urljoin("https://www.governmentjobs.com", a["href"]),
                                      location=_find_location(_container(a)),
                                      req_id=m.group(1), source="governmentjobs")
            if out:
                break
    if not out and err:
        raise SourceError(f"governmentjobs {agency}: {err}")
    return list(out.values())


def governmentjobs_search(cfg: dict, queries: list[str]) -> list[Job]:
    """National keyword search across every NEOGOV employer (cities, PUDs, counties)."""
    out: dict[str, Job] = {}
    err = None
    pat = re.compile(r"/(?:jobs|careers/[\w-]+/jobs)/(\d+)(?:-\d+)?/", re.I)
    for kw in cfg.get("keywords", []):
        for page in range(1, 4):
            url = f"https://www.governmentjobs.com/jobs?keyword={quote_plus(kw)}&page={page}"
            try:
                html = http.get(url, headers={"X-Requested-With": "XMLHttpRequest"}).text
            except Exception as e:  # noqa: BLE001
                err = err or e
                break
            new = 0
            for a in _soup(html).find_all("a", href=True):
                m = pat.search(a["href"])
                if not m or m.group(1) in out or "newprint" in a["href"]:
                    continue
                title = _text(a)
                if len(title) < 4:
                    continue
                c = _container(a)
                emp_el = c.find(attrs={"class": re.compile(r"agency|employer|company|org", re.I)}) \
                    if c else None
                out[m.group(1)] = Job(employer=_text(emp_el) or "GovernmentJobs.com employer",
                                      title=title,
                                      url=urljoin("https://www.governmentjobs.com", a["href"]),
                                      location=_find_location(c), req_id=m.group(1),
                                      source="governmentjobs_search",
                                      extra={"needs_detail": True, "employer_from_detail": True})
                new += 1
            if new == 0:
                break
    if not out and err:
        raise SourceError(f"governmentjobs search: {err}")
    return list(out.values())


# ---------- careers.electric.coop (NRECA) ----------
COOP_JSON = re.compile(r'"jobPath":"(/jobs/(\d+)/[^"]+)"[^{}]*?"jobTitle":"([^"]+)"')


def electric_coop(cfg: dict, queries: list[str]) -> list[Job]:
    out: dict[str, Job] = {}
    err = None
    for kw in cfg.get("keywords", []):
        try:
            html = http.get(f"https://careers.electric.coop/jobs/?keywords={quote_plus(kw)}").text
        except Exception as e:  # noqa: BLE001
            err = err or e
            continue
        for path, jid, title in COOP_JSON.findall(html):
            out.setdefault(jid, Job(employer="Electric co-op (careers.electric.coop)",
                                    title=json.loads(f'"{title}"'),
                                    url="https://careers.electric.coop" + path, req_id=jid,
                                    source="electric_coop",
                                    extra={"needs_detail": True, "employer_from_detail": True}))
        if not out:  # page layout changed: fall back to plain links
            for a in _soup(html).find_all("a", href=re.compile(r"^/jobs/\d+/")):
                jid = a["href"].split("/")[2]
                out.setdefault(jid, Job(employer="Electric co-op (careers.electric.coop)",
                                        title=_text(a), url="https://careers.electric.coop" +
                                        a["href"], req_id=jid, source="electric_coop",
                                        extra={"needs_detail": True, "employer_from_detail": True}))
    if not out and err:
        raise SourceError(f"careers.electric.coop: {err}")
    return list(out.values())


# ---------- Generic page reader ----------
JOBISH = re.compile(r"operat|dispatch|coordinat|control|grid|reliab|system|trainee|engineer|"
                    r"technician|analyst|specialist|supervisor", re.I)


def _generic_parse(cfg: dict, url: str, html: str) -> dict[str, Job]:
    out: dict[str, Job] = {}
    for p in jsonld_jobs(html):
        link = p.get("url") or url
        out[link] = Job(employer=cfg["name"], title=p.get("title", ""), url=link,
                        location=jsonld_location(p), posted=(p.get("datePosted") or "")[:10],
                        req_id=p.get("identifier", {}).get("value", link)
                        if isinstance(p.get("identifier"), dict) else link, source="generic")
    link_pat = re.compile(cfg["link_pattern"]) if cfg.get("link_pattern") else None
    for a in _soup(html).find_all("a", href=True):
        href = urljoin(url, a["href"])
        text = _text(a)
        if href in out or not (5 <= len(text) <= 140):
            continue
        if link_pat:
            if not link_pat.search(href):
                continue
        elif not JOBISH.search(text):
            continue
        out[href] = Job(employer=cfg["name"], title=text, url=href,
                        location=_find_location(_container(a)) or cfg.get("default_location", ""),
                        req_id=href, source="generic",
                        extra={"needs_detail": not cfg.get("default_location")})
    return out


def generic(cfg: dict, queries: list[str]) -> list[Job]:
    url = cfg["url"]
    out: dict[str, Job] = {}
    err = None
    try:
        r = http.get(url)
        out = _generic_parse(cfg, r.url, r.text)
    except Exception as e:  # noqa: BLE001
        err = e
    if not out:
        from .. import browser
        if browser.available():
            try:
                final, html = browser.html(url)
                out = _generic_parse(cfg, final, html)
            except Exception as e:  # noqa: BLE001
                err = err or e
    if not out and err:
        raise SourceError(f"generic {url}: {err}")
    return list(out.values())


# ---------- DirectEmployers job sites (e.g. getintoenergy.jobs) via their RSS feeds ----------
DE_TITLE = re.compile(r"^\((?:USA?)-([A-Z]{2})-([^)]+)\)\s*(.+)$")
DE_COMPANY = re.compile(r"Company:\s*(.+?)(?=\s{2,}|\s+(?:Mobility|Job ID|Location|Req|Posted)\b|$)")


def directemployers_rss(cfg: dict, queries: list[str]) -> list[Job]:
    base = cfg.get("base", "https://getintoenergy.jobs").rstrip("/")
    out: dict[str, Job] = {}
    err = None
    for kw in cfg.get("keywords", []):
        try:
            xml = http.get(f"{base}/jobs/feed/rss/", params={"q": kw}).text
        except Exception as e:  # noqa: BLE001
            err = err or e
            continue
        for item in BeautifulSoup(xml, "html.parser").find_all("item"):
            title = _text(item.find("title"))
            guid = item.find("guid")
            link = (guid.text.strip() if guid else "") or _text(item.find("link"))
            if not link or link in out:
                continue
            loc = ""
            m = DE_TITLE.match(title)
            if m:
                loc, title = f"{m.group(2).strip()}, {m.group(1)}", m.group(3).strip()
            desc = BeautifulSoup(item.find("description").text if item.find("description")
                                 else "", "html.parser").get_text(" ")
            desc = re.sub(r"[ \t]+", " ", desc)
            cm = DE_COMPANY.search(desc)
            company = cm.group(1).strip(" .,") if cm else ""
            if company.isupper():
                company = company.title()
            out[link] = Job(employer=company or cfg.get("label", "Get Into Energy listing"),
                            title=title, url=link, location=loc,
                            posted=_text(item.find("pubdate"))[:16], req_id=link,
                            source="directemployers_rss",
                            extra={"detail": {"kind": "text", "text": desc[:20000]}})
    if not out and err:
        raise SourceError(f"{base} feed: {err}")
    return list(out.values())
