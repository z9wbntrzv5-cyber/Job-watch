"""Offline tests: every adapter is fed a saved sample response instead of the live site."""
import json
from pathlib import Path

import pytest
import yaml

from jobwatch import http
from jobwatch.filters import RoleFilter
from jobwatch.geo import Geo, parse_places, is_non_us
from jobwatch.sources import apis, auto, html_sources, workday

ROOT = Path(__file__).resolve().parent.parent
FIX = Path(__file__).parent / "fixtures"
SETTINGS = yaml.safe_load((ROOT / "config/settings.yml").read_text())


class FakeResp:
    def __init__(self, text="", data=None, url=""):
        self.text = text if data is None else json.dumps(data)
        self._data = data
        self.url = url
        self.status_code = 200

    def json(self):
        return self._data if self._data is not None else json.loads(self.text)

    def raise_for_status(self):
        pass


@pytest.fixture
def fake_http(monkeypatch):
    routes = []

    def add(match, resp):
        routes.append((match, resp))

    def handler(url, **kw):
        for m, r in routes:
            if m in url:
                return r(url, kw) if callable(r) else r
        raise RuntimeError(f"no fake route for {url}")

    monkeypatch.setattr(http, "get", handler)
    monkeypatch.setattr(http, "post", handler)
    monkeypatch.setattr(http, "request_once", lambda method, url, **kw: handler(url, **kw))
    return add


# ---------------- role filter ----------------
KEEP = [
    "Associate System Operator", "NERC RC System Operator", "Power System Operator/Dispatcher",
    "Transmission System Supervisor - Electric",
    "Electric Utility System Operator - Transmission and Distribution (NERC Certification Rate)",
    "Reliability Coordinator - NERC Certified System Operator (NCSO)", "Power Dispatcher",
    "System Dispatcher", "Control Center Operator",
    "Operator, Transmission, Electric Control Centre Operations",
    "Regional System Operator or Senior - Temporary", "Load Serving Operator Trainee",
    "Power Grid Operations Associate", "Transmission Dispatcher (Onsite)",
    "Generation Dispatcher (Onsite)", "ECC Transmission Operator", "ECC BA Operator Trainee",
    "AGC Power Dispatcher 1, 2, Senior", "Distribution System Operator 1, 2, Senior",
    "Transmission System Coordinator (ALL LEVELS)", "Electric Systems Operator", "Grid Operator IV",
    "Senior NERC Certified System Operator, Renewable Energy", "System Operator I, II or Senior",
    "Associate Distribution System Operator", "Day Ahead Balancing Operator or Senior",
]
DROP = [
    "Heavy Equipment Operator", "Gas System Operator", "Water System Operator I, II, III",
    "Hydrovac Operator", "EMS System Analyst", "Planning Engineer Sr", "Transmission Intern",
    "Transmission Gas Controller Trainee", "Dispatch & Communications Specialist",
    "Transportation Telecommunications Specialist 1 - Dispatcher", "Director, Region System Operations",
    "Customer Service Administrator", "Operator 1-12",
]


@pytest.mark.parametrize("title", KEEP)
def test_role_keep(title):
    assert RoleFilter(SETTINGS["roles"]).match(title), title


@pytest.mark.parametrize("title", DROP)
def test_role_drop(title):
    assert not RoleFilter(SETTINGS["roles"]).match(title), title


def test_grid_only_broad():
    rf = RoleFilter(SETTINGS["roles"])
    assert not rf.match("Operator - II, III or Senior")
    assert rf.match("Operator - II, III or Senior", grid_only=True)
    assert rf.match("Day-Ahead Operator - Sr, III, II or I", grid_only=True)


def test_plant_toggle():
    cfg = dict(SETTINGS["roles"], include_power_plant_control_rooms=False)
    assert not RoleFilter(cfg).match("Control Room Operator B - Hobbs Plant")
    assert RoleFilter(SETTINGS["roles"]).match("Control Room Operator B - Hobbs Plant")


# ---------------- location parsing ----------------
@pytest.mark.parametrize("text,expect", [
    ("US-Indianapolis-IN", [("Indianapolis", "IN")]),
    ("Redmond, WA, US, 98052", [("Redmond", "WA")]),
    ("PORTLAND, OR, US, 97232", [("Portland", "OR")]),
    ("Rensselaer, New York, United States", [("Rensselaer", "NY")]),
    ("Westminster, Colorado", [("Westminster", "CO")]),
    ("Holyoke, MA / Windsor, CT", [("Holyoke", "MA"), ("Windsor", "CT")]),
    ("System Control Center, 614 NW 46th St., Seattle, WA", [("Seattle", "WA")]),
    ("US-CO-Denver", [("Denver", "CO")]),
    ("Carmel, IN | Little Rock, AR", [("Carmel", "IN"), ("Little Rock", "AR")]),
])
def test_parse_places(text, expect):
    assert parse_places(text) == expect


def test_non_us():
    assert is_non_us("Warwick, United Kingdom")
    assert is_non_us("Calgary, Alberta, Canada")
    assert not is_non_us("Manchester, NH")


def test_ski_distance(tmp_path):
    g = Geo(tmp_path / "cache.json", ROOT / "data/ski_areas.csv", SETTINGS["ski"])
    g.cache = {"Westminster|CO": [39.8367, -105.0372], "Taylor|TX": [30.5708, -97.4094],
               "Carmel|IN": [39.9784, -86.1180], "Folsom|CA": [38.6780, -121.1761]}
    co = g.annotate("Westminster, CO")
    assert co["ski_friendly"] and co["ski_hours"] < 1.5
    tx = g.annotate("Taylor, TX")
    assert not tx["ski_friendly"]
    assert g.annotate("Carmel, IN")["ski_friendly"]          # Perfect North ~2 h
    assert g.annotate("Folsom, CA")["ski_friendly"]          # Tahoe
    multi = g.annotate("Taylor, TX | Westminster, CO")
    assert multi["place"] == "Westminster, CO"


# ---------------- adapters ----------------
def test_workday(fake_http):
    page = {"total": 2, "jobPostings": [
        {"title": "NERC RC System Operator", "externalPath": "/job/Taylor-TX/NERC-RC_R2316-1",
         "locationsText": "Taylor, TX", "postedOn": "Posted 2 Days Ago", "bulletFields": ["R2316"]},
        {"title": "EMS System Analyst", "externalPath": "/job/Multi/EMS_R2533",
         "locationsText": "2 Locations", "postedOn": "Posted Today", "bulletFields": ["R2533"]}]}
    fake_http("/wday/cxs/ercot/ercot_careers/jobs", FakeResp(data=page))
    fake_http("/wday/cxs/ercot/ercot_careers/job/Multi", FakeResp(data={"jobPostingInfo": {
        "location": "Taylor, TX", "additionalLocations": ["Austin, TX"]}}))
    jobs = workday.fetch({"name": "ERCOT", "host": "ercot.wd1.myworkdayjobs.com",
                          "site": "ercot_careers"}, ["operator"])
    assert len(jobs) == 2
    assert jobs[0].url == ("https://ercot.wd1.myworkdayjobs.com/en-US/ercot_careers"
                           "/job/Taylor-TX/NERC-RC_R2316-1")
    assert jobs[1].location == "Taylor, TX | Austin, TX"


def test_successfactors(fake_http):
    fake_http("jobs.pse.com/search/", lambda url, kw: FakeResp(
        (FIX / "successfactors.html").read_text() if "startrow=0" in url else "<html></html>"))
    jobs = html_sources.successfactors({"name": "PSE", "base": "https://jobs.pse.com"},
                                       ["operator"])
    assert [j.title for j in jobs] == ["System Operator Trainee", "Supervisor Power Dispatch"]
    assert jobs[0].location == "Redmond, WA, US, 98052"
    assert jobs[0].req_id == "1421170900"


def test_radancy(fake_http):
    fake_http("careers.tristate.coop/search-jobs/operator", lambda url, kw: FakeResp(
        (FIX / "radancy.html").read_text() if "?p=" not in url else "<html></html>"))
    jobs = html_sources.radancy({"name": "Tri-State", "base": "https://careers.tristate.coop"},
                                ["operator"])
    assert len(jobs) == 2
    assert jobs[0].title == "System Operator I, II or Senior"
    assert jobs[0].location == "Westminster, Colorado"
    assert jobs[1].location == "Westminster, CO"        # from the URL slug


def test_greenhouse_and_smartrecruiters(fake_http):
    fake_http("boards-api.greenhouse.io/v1/boards/nyiso/jobs", FakeResp(data={"jobs": [
        {"id": 5233747007, "title": "System Operator Trainer",
         "absolute_url": "https://job-boards.greenhouse.io/nyiso/jobs/5233747007",
         "location": {"name": "Rensselaer, New York, United States"},
         "updated_at": "2026-12-01T10:00:00-05:00"}]}))
    g = apis.greenhouse({"name": "NYISO", "board": "nyiso"}, [])
    assert g[0].location.startswith("Rensselaer")
    fake_http("api.smartrecruiters.com/v1/companies/CaliforniaISO/postings", FakeResp(data={
        "totalFound": 1, "content": [{"id": "743999683828204", "name": "Transmission Dispatcher",
                                      "releasedDate": "2026-12-10T00:00:00Z",
                                      "location": {"city": "Folsom", "region": "CA",
                                                   "country": "us"}}]}))
    s = apis.smartrecruiters({"name": "CAISO", "company": "CaliforniaISO"}, [])
    assert s[0].location == "Folsom, CA, US"
    assert s[0].url.endswith("/CaliforniaISO/743999683828204")


def test_electric_coop(fake_http):
    blob = ('{"22318836":{"jobPath":"/jobs/22318836/principal-market-operator","source":"naylor",'
            '"job":"22318836","jobTitle":"Principal Market Operator"},"22270534":{"jobPath":'
            '"/jobs/22270534/system-operator-ii","source":"naylor","job":"22270534",'
            '"jobTitle":"System Operator II"}}')
    fake_http("careers.electric.coop/jobs/", FakeResp(f"<script>var x={blob}</script>"))
    jobs = html_sources.electric_coop({"keywords": ["system operator"]}, [])
    assert {j.title for j in jobs} == {"Principal Market Operator", "System Operator II"}


def test_jsonld_enrich(fake_http):
    from jobwatch.models import Job
    page = ('<script type="application/ld+json">{"@context":"https://schema.org","@type":'
            '"JobPosting","title":"System Operator","datePosted":"2026-12-12",'
            '"hiringOrganization":{"name":"Holy Cross Energy"},"jobLocation":{"@type":"Place",'
            '"address":{"addressLocality":"Glenwood Springs","addressRegion":"CO",'
            '"addressCountry":"US"}}}</script>')
    fake_http("careers.electric.coop/jobs/1/", FakeResp(page))
    j = Job(employer="x", title="System Operator", url="https://careers.electric.coop/jobs/1/so",
            extra={"needs_detail": True, "employer_from_detail": True})
    html_sources.enrich_from_detail(j)
    assert j.location == "Glenwood Springs, CO, US" and j.employer == "Holy Cross Energy"


def test_generic_link_pattern(fake_http):
    html = ('<a href="/about/careers/open-positions/power-grid-operations-trainee">Power Grid '
            'Operations Trainee</a><a href="/about/careers/benefits">Benefits</a>')
    fake_http("iso-ne.com", FakeResp(html))
    jobs = html_sources.generic({"name": "ISO-NE", "url": "https://www.iso-ne.com/about/careers/"
                                 "open-positions", "link_pattern": r"/open-positions/[a-z0-9-]+",
                                 "default_location": "Holyoke, MA"}, [])
    assert len(jobs) == 1 and jobs[0].location == "Holyoke, MA"


# ---------------- auto-detection ----------------
@pytest.mark.parametrize("snippet,expect", [
    ('<a href="https://aes.wd1.myworkdayjobs.com/en-US/AES_US">', {"type": "workday",
     "host": "aes.wd1.myworkdayjobs.com", "site": "AES_US"}),
    ('<iframe src="https://careers-xcel.icims.com/jobs">', {"type": "icims",
     "host": "careers-xcel.icims.com"}),
    ('https://eeho.fa.us2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/CX_1/requisitions',
     {"type": "oracle", "host": "eeho.fa.us2.oraclecloud.com", "lang": "en", "site": "CX_1"}),
    ('https://recruiting.ultipro.com/SOU1048SPPI/JobBoard/abc-123/', {"type": "ultipro",
     "host": "recruiting.ultipro.com", "tenant": "SOU1048SPPI", "board": "abc-123"}),
    ('https://recruiting2.ultipro.com/AVI1000AMAST/JobBoard/36-ab/?q=', {"type": "ultipro",
     "host": "recruiting2.ultipro.com", "tenant": "AVI1000AMAST", "board": "36-ab"}),
    ('https://phh.tbe.taleo.net/phh01/ats/careers/v2/viewRequisition?org=CSU&cws=53&rid=18617',
     {"type": "generic", "url": "https://phh.tbe.taleo.net/phh01/ats/careers/v2/searchResults"
      "?org=CSU&cws=53", "link_pattern": r"viewRequisition\?org=CSU&cws=53&rid=\d+"}),
    ('<a href="https://greenmountainpower.applicantpro.com/jobs/">', {"type": "generic",
     "url": "https://greenmountainpower.applicantpro.com/jobs/",
     "link_pattern": r"applicantpro\.com/jobs/\d+"}),
    ('<a href="https://velco.wd12.myworkdayjobs.com/VELCO">', {"type": "workday",
     "host": "velco.wd12.myworkdayjobs.com", "site": "VELCO"}),
    ('<a href="https://www.governmentjobs.com/careers/seattle">', {"type": "governmentjobs",
     "agency": "seattle"}),
])
def test_detect(snippet, expect):
    assert auto.detect_in("https://example.com/careers", snippet) == expect


def test_detect_successfactors():
    assert auto.detect_in("https://jobs.pse.com/search/", '<a class="jobTitle-link" href="/job/x/1/">'
                          ) == {"type": "successfactors", "base": "https://jobs.pse.com"}


# ---------- blocked Workday -> browser path ----------
def test_workday_blocked_uses_browser(fake_http, monkeypatch):
    from jobwatch import browser
    fake_http("/wday/cxs/", FakeResp())
    blocked = FakeResp()
    blocked.status_code = 429
    monkeypatch.setattr(http, "request_once", lambda m, u, **kw: blocked)
    monkeypatch.setattr(browser, "available", lambda: True)
    first = {"total": 21, "jobPostings": [{"title": "Associate System Operator",
             "externalPath": "/job/Manchester-NH/A_R1", "locationsText": "Manchester, NH",
             "bulletFields": ["R1"]}]}
    monkeypatch.setattr(browser, "goto_capture", lambda url, match: [first])
    calls = []

    def fj(url, method="POST", body=None):
        calls.append(body)
        return 200, {"jobPostings": [{"title": "Distribution System Operator",
                                      "externalPath": "/job/Berlin-CT/B_R2",
                                      "locationsText": "Berlin, CT", "bulletFields": ["R2"]}]}
    monkeypatch.setattr(browser, "fetch_json", fj)
    jobs = workday.fetch({"name": "Eversource", "host": "eversource.wd1.myworkdayjobs.com",
                          "site": "ExternalSite"}, ["operator"])
    assert {j.title for j in jobs} == {"Associate System Operator", "Distribution System Operator"}
    assert calls[0]["offset"] == 20


def test_ultipro_browser(monkeypatch):
    from jobwatch import browser
    bad = FakeResp()
    bad.status_code = 404
    monkeypatch.setattr(http, "request_once", lambda m, u, **kw: bad)
    monkeypatch.setattr(browser, "available", lambda: True)
    base = "https://recruiting.ultipro.com/MID1029MISO/JobBoard/362b"
    monkeypatch.setattr(browser, "links", lambda url, pat, **kw: [
        {"href": base + "/OpportunityDetail?opportunityId=7430d8df", "text": "Senior Day Ahead Operator",
         "ctx": "Senior Day Ahead Operator Dec 3, 2026 Carmel, IN 46032, USA Operations Full Time "
                "Requisition #: SENIO002891 On-site"}])
    jobs = apis.ultipro({"name": "MISO", "tenant": "MID1029MISO", "board": "362b"}, [])
    assert jobs[0].location == "Carmel, IN" and jobs[0].req_id == "SENIO002891"


def test_directemployers_rss(fake_http):
    xml = ("<rss><channel><item><title>(USA-SD-Rapid City) Systems Operator I, II or Senior</title>"
           "<link>https://getintoenergy.jobs/96834217F43744A8</link>"
           "<description>&lt;p&gt;Location: Rapid City, SD, US&lt;/p&gt; Company: BLACK HILLS ENERGY "
           " Job ID: 35504 The System Operator will...</description>"
           "<pubDate>Fri, 18 Dec 2026 23:37:15 -0500</pubDate>"
           "<guid>https://getintoenergy.jobs/96834217F43744A8</guid></item></channel></rss>")
    fake_http("getintoenergy.jobs/jobs/feed/rss/", FakeResp(xml))
    jobs = html_sources.directemployers_rss({"base": "https://getintoenergy.jobs",
                                             "keywords": ["system operator"]}, [])
    j = jobs[0]
    assert (j.title, j.location, j.employer) == ("Systems Operator I, II or Senior",
                                                 "Rapid City, SD", "Black Hills Energy")


# ---------------- pay ----------------
from jobwatch.pay import parse_pay, from_jsonld  # noqa: E402


@pytest.mark.parametrize("text,shown,lo", [
    ("Salary: $ 71100 to $ 156250 Annually", "$71,100–$156,250/yr", 71100),
    ("The hourly rate for this position is $45.52 .", "$45.52/hr", 94682),
    ("Job Type: Skilled Trades & Craft Pay Range $65.15 Location", "$65.15/hr", 135512),
    ("HOURLY RANGE: $65.61 - $66.61", "$65.61–$66.61/hr", 136469),
    ("Wage: 103150 to 170200", "$103,150–$170,200/yr", 103150),
    ("Salary3,319.68 Month", "$3,320/mo", 39836),
    ("We offer a $5,000 sign-on bonus. Pay: $40.10 - $48.30 per hour", "$40.10–$48.30/hr", 83408),
    ("$100K - $137K/yr", "$100,000–$137,000/yr", 100000),
])
def test_parse_pay(text, shown, lo):
    got = parse_pay(text)
    assert got["pay"].split(" (")[0] == shown and got["pay_min"] == lo


@pytest.mark.parametrize("text", [
    "a world leading $50 billion dollar electricity market",
    "Deductible of $1,500 per year applies",
    "Relocation assistance up to $10,000 is available",
    "No pay information here.",
])
def test_parse_pay_ignores(text):
    assert parse_pay(text) is None


def test_pay_from_jsonld():
    got = from_jsonld({"@type": "MonetaryAmount", "value": {"minValue": 38.5, "maxValue": 52,
                                                            "unitText": "HOUR"}})
    assert got["pay_min"] == 80080 and got["pay_max"] == 108160


def test_details_greenhouse_pay_transparency(fake_http):
    from jobwatch import details
    from jobwatch.models import Job
    fake_http("boards-api.greenhouse.io/v1/boards/nyiso/jobs/1", FakeResp(data={
        "content": "&lt;p&gt;Shift work&lt;/p&gt;",
        "pay_input_ranges": [{"min_cents": 9500000, "max_cents": 12500000}]}))
    j = Job(employer="NYISO", title="System Operator", url="https://x",
            extra={"detail": {"kind": "greenhouse",
                              "api": "https://boards-api.greenhouse.io/v1/boards/nyiso/jobs/1"}})
    pay, text = details.lookup(j)
    assert pay["pay"] == "$95,000–$125,000/yr" and "Shift work" in text


def test_details_page_jsonld(fake_http):
    from jobwatch import details
    from jobwatch.models import Job
    page = ('<script type="application/ld+json">{"@type":"JobPosting","title":"x","baseSalary":'
            '{"@type":"MonetaryAmount","currency":"USD","value":{"@type":"QuantitativeValue",'
            '"minValue":110000,"maxValue":140000,"unitText":"YEAR"}}}</script>' + "x" * 3000)
    fake_http("careers.pacificorp.com/job/1", FakeResp(page))
    pay, _ = details.lookup(Job(employer="P", title="t", url="https://careers.pacificorp.com/job/1"))
    assert pay["pay"] == "$110,000–$140,000/yr"


# ---------------- NERC certification ----------------
from jobwatch.cert import classify  # noqa: E402


@pytest.mark.parametrize("title,text,status,creds,months", [
    ("System Operator", "Must possess a current NERC Reliability Coordinator (RC) certification.",
     "required", ["RC"], None),
    ("Transmission Operator", "Must obtain NERC certification at the Transmission Operator level "
     "within six (6) months of hire.", "obtain", ["TO"], 6),
    ("Grid Operator IV", "NERC certification (RC, BT, or TO) preferred.", "preferred",
     ["RC", "BT", "TO"], None),
    ("System Operator Trainee", "", "trainee", [], None),
    ("Load Serving Operator", "NERC System Operator Certification is required within 12 months "
     "of employment.", "obtain", [], 12),
    ("Operator", "Ability to obtain NERC certification within 1 year of hire.", "obtain", [], 12),
    ("System Operator", "Supports NERC CIP compliance and FERC audits.", "", [], None),
    ("Senior NERC Certified System Operator", "", "required", [], None),
    ("Operator II", "Must hold NERC Balancing, Interchange and Transmission (BT) certification.",
     "required", ["BT"], None),
    ("x", "Report to the manager. NERC certification required, to be maintained.", "required",
     [], None),
])
def test_cert(title, text, status, creds, months):
    r = classify(title, text)
    assert (r["status"], r["creds"], r["months"]) == (status, creds, months)


# ---------------- mountain sizes ----------------
def test_mountain_sizes(tmp_path):
    g = Geo(tmp_path / "c.json", ROOT / "data/ski_areas.csv", SETTINGS["ski"])
    bs = g.ski_info((42.99, -71.46))["by_size"]          # Manchester, NH
    assert bs["S"]["hours"] <= bs["M"]["hours"] <= bs["L"]["hours"] <= bs["XL"]["hours"]
    assert bs["L"]["size"] in ("L", "XL") and bs["XL"]["size"] == "XL"
    g2 = Geo(tmp_path / "c.json", ROOT / "data/ski_areas.csv", dict(SETTINGS["ski"], min_size="XL"))
    co = g2.ski_info((39.84, -105.04))                    # Westminster, CO
    assert co["ski_friendly"] and co["nearest_size"] == "XL"
    nh = g2.ski_info((42.99, -71.46))
    assert not nh["ski_friendly"]                         # no XL resort within 3 h of NH
