"""Open a matching job's own posting once and pull out its pay (and description text)."""
from __future__ import annotations

import html as htmllib
import re

from bs4 import BeautifulSoup

from . import browser, http
from .models import Job
from .pay import from_jsonld, parse_pay
from .sources.html_sources import jsonld_jobs

BLOCKED = {401, 403, 405, 429, 503}


def _text(html: str) -> str:
    soup = BeautifulSoup(html or "", "html.parser")
    for t in soup(["script", "style", "noscript"]):
        t.decompose()
    return re.sub(r"\s+", " ", soup.get_text(" ")).strip()


def _page(url: str) -> str:
    """HTML of a job page; falls back to the headless browser when a site refuses."""
    try:
        r = http.request_once("GET", url)
        if r.status_code == 200 and len(r.text) > 2000 and "enable javascript" not in r.text.lower():
            return r.text
        if r.status_code not in BLOCKED and r.status_code != 200:
            return ""
    except Exception:
        pass
    if browser.available():
        try:
            return browser.html(url)[1]
        except Exception:
            return ""
    return ""


def _from_html(html: str) -> tuple[dict | None, str]:
    for p in jsonld_jobs(html):
        pay = from_jsonld(p.get("baseSalary"))
        if pay:
            return pay, _text(p.get("description", ""))
    text = _text(html)
    return parse_pay(text), text


def lookup(job: Job) -> tuple[dict | None, str]:
    """Return (pay or None, description text). Uses the board's own API where there is one."""
    d = job.extra.get("detail") or {}
    kind = d.get("kind")
    try:
        if kind == "text":                                  # list view already had the text
            return parse_pay(d["text"]), d["text"]
        if kind == "greenhouse":
            r = http.get(d["api"], params={"pay_transparency": "true"})
            data = r.json()
            for rng in data.get("pay_input_ranges") or []:
                lo, hi = rng.get("min_cents"), rng.get("max_cents")
                if lo and hi:
                    pay = parse_pay(f"Pay range: ${lo / 100:,.2f} to ${hi / 100:,.2f}")
                    if pay:
                        return pay, _text(htmllib.unescape(data.get("content", "")))
            text = _text(htmllib.unescape(data.get("content", "")))
            return parse_pay(text), text
        if kind == "smartrecruiters":
            data = http.get(d["api"]).json()
            secs = (data.get("jobAd") or {}).get("sections") or {}
            text = _text(" ".join((v or {}).get("text", "") for v in secs.values()))
            comp = data.get("compensation") or {}
            if comp.get("min") and comp.get("max"):
                pay = parse_pay(f"Pay: ${comp['min']:,} to ${comp['max']:,} "
                                f"{'per hour' if 'HOUR' in str(comp).upper() else ''}")
                if pay:
                    return pay, text
            return parse_pay(text), text
        if kind == "oracle":
            data = http.get(d["api"], headers={"Accept": "application/json"}).json()
            item = (data.get("items") or [{}])[0]
            text = _text(" ".join(str(item.get(k) or "") for k in (
                "ExternalDescriptionStr", "ExternalResponsibilitiesStr",
                "ExternalQualificationsStr", "CorporateDescriptionStr")))
            return parse_pay(text), text
        if kind == "workday":
            r = http.request_once("GET", d["api"], headers={"Accept": "application/json"})
            if r.status_code == 200:
                info = r.json().get("jobPostingInfo", {})
                text = _text(info.get("jobDescription", ""))
                return parse_pay(text), text
            # blocked: read the rendered job page instead
    except Exception:
        pass
    html = _page(job.url)
    return _from_html(html) if html else (None, "")
