"""Find which applicant-tracking system an employer uses, starting from its careers page."""
from __future__ import annotations

import re
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from .. import http

# Each pattern turns a URL/HTML snippet into an adapter config.
PATTERNS: list[tuple[str, re.Pattern, callable]] = [
    ("workday", re.compile(
        r"https?://([\w-]+)\.(wd\d+)\.myworkdayjobs\.com/(?:[a-z]{2}-[A-Z]{2}/)?([\w-]+)"),
     lambda m: {"type": "workday", "host": f"{m[1]}.{m[2]}.myworkdayjobs.com", "site": m[3]}),
    ("smartrecruiters", re.compile(r"(?:jobs|careers)\.smartrecruiters\.com/([\w-]+)"),
     lambda m: {"type": "smartrecruiters", "company": m[1]}),
    ("greenhouse", re.compile(
        r"(?:job-boards|boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_board\?for=)?([\w-]+)"),
     lambda m: {"type": "greenhouse", "board": m[1]}),
    ("lever", re.compile(r"jobs\.lever\.co/([\w-]+)"),
     lambda m: {"type": "lever", "company": m[1]}),
    ("breezy", re.compile(r"https?://([\w-]+)\.breezy\.hr"),
     lambda m: {"type": "breezy", "company": m[1]}),
    ("oracle", re.compile(
        r"https?://([\w.-]+\.oraclecloud\.com)/hcmUI/CandidateExperience/([a-z]{2})(?:-[A-Z]{2})?"
        r"/sites/([\w-]+)"),
     lambda m: {"type": "oracle", "host": m[1], "lang": m[2], "site": m[3]}),
    ("ultipro", re.compile(r"(recruiting2?\.ultipro\.com)/(\w+)/JobBoard/([\w-]+)", re.I),
     lambda m: {"type": "ultipro", "host": m[1].lower(), "tenant": m[2], "board": m[3]}),
    ("taleo_tbe", re.compile(
        r"https?://(\w+\.tbe\.taleo\.net)/(\w+)/ats/careers/(?:v2/)?\w+(?:\.jsp)?\?org=(\w+)&(?:amp;)?cws=(\d+)"),
     lambda m: {"type": "generic",
                "url": f"https://{m[1]}/{m[2]}/ats/careers/v2/searchResults?org={m[3]}&cws={m[4]}",
                "link_pattern": rf"viewRequisition\?org={m[3]}&cws={m[4]}&rid=\d+"}),
    ("applicantpro", re.compile(r"https?://([\w-]+)\.applicantpro\.com"),
     lambda m: {"type": "generic", "url": f"https://{m[1]}.applicantpro.com/jobs/",
                "link_pattern": r"applicantpro\.com/jobs/\d+"}),
    ("icims", re.compile(r"https?://([\w-]+\.icims\.com)"),
     lambda m: {"type": "icims", "host": m[1]}),
    ("governmentjobs", re.compile(r"governmentjobs\.com/careers/([\w-]+)", re.I),
     lambda m: {"type": "governmentjobs", "agency": m[1]}),
]
SKIP_HOST = {"www.icims.com", "careers.icims.com"}
GREENHOUSE_NOISE = {"embed", "v1", "jobs"}


def detect_in(url: str, html: str) -> dict | None:
    blob = url + "\n" + html
    for _, pat, build in PATTERNS:
        for m in pat.finditer(blob):
            cfg = build(m)
            if cfg.get("host") in SKIP_HOST or cfg.get("board") in GREENHOUSE_NOISE \
                    or cfg.get("site") in ("wday", "job") or cfg.get("company") in ("www", "app"):
                continue
            return cfg
    low = html.lower()
    base = f"{urlparse(url).scheme}://{urlparse(url).netloc}"
    if "jobtitle-link" in low or "/services/rss/job" in low or "rmkcdn" in low \
            or ("successfactors" in low and "/search/?q=" in low):
        return {"type": "successfactors", "base": base}
    if "search-jobs" in low and ("radancy" in low or "tbcdn" in low or "talentbrew" in low):
        return {"type": "radancy", "base": base}
    return None


def candidates(cfg: dict) -> list[str]:
    urls = list(cfg.get("urls", []))
    d = cfg.get("domain")
    if d:
        urls += [f"https://careers.{d}/", f"https://jobs.{d}/", f"https://www.{d}/careers",
                 f"https://www.{d}/about-us/careers", f"https://www.{d}/about/careers",
                 f"https://www.{d}/careers/job-openings", f"https://www.{d}/jobs",
                 f"https://{d}/careers"]
    seen, out = set(), []
    for u in urls:
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out


LINKY = re.compile(r"job|career|opening|position|opportunit|search|apply|employment", re.I)


def discover(cfg: dict, log=print) -> dict | None:
    """Return an adapter config (type + params) or None. Visits at most ~14 pages."""
    budget = 14
    for start in candidates(cfg):
        if budget <= 0:
            break
        budget -= 1
        try:
            r = http.get(start, allow_redirects=True, timeout=12)
        except Exception:
            continue
        found = detect_in(r.url, r.text)
        if found:
            return found
        # one level deeper: links that look like "view openings"
        soup = BeautifulSoup(r.text, "html.parser")
        links = []
        for a in soup.find_all("a", href=True):
            href = urljoin(r.url, a["href"])
            if LINKY.search(a.get_text(" ", strip=True) + " " + href) and href.startswith("http"):
                found = detect_in(href, "")
                if found:
                    return found
                links.append(href)
        for href in list(dict.fromkeys(links))[:5]:
            if budget <= 0:
                break
            budget -= 1
            try:
                r2 = http.get(href, allow_redirects=True, timeout=12)
            except Exception:
                continue
            found = detect_in(r2.url, r2.text)
            if found:
                return found
    return None
