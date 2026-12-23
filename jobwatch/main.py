"""Entry point.

  python -m jobwatch run [--dry-run]      check every board, update data, send alerts
  python -m jobwatch test "Employer name"  read one board and print what matches (changes nothing)
  python -m jobwatch discover              re-detect the system behind every `type: auto` employer
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import traceback
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml

from . import browser, details, http, notify, report
from .cert import classify as classify_cert
from .filters import RoleFilter
from .geo import Geo
from .models import Job, SourceError
from .sources import ADAPTERS, QUERIES
from .sources.auto import discover
from .sources.html_sources import enrich_from_detail
from .sources.usajobs import Skipped

ROOT = Path(__file__).resolve().parent.parent
CFG, DATA, DOCS = ROOT / "config", ROOT / "data", ROOT / "docs"
RESOLVE_DAYS = 14
MAX_DETAIL_FETCHES = 60
MAX_PAY_LOOKUPS = 120                # job postings opened per run to read pay/cert (new jobs first)
DETAIL_VERSION = 2                   # bump to re-read every posting after the reader improves
PAY_RECHECK_DAYS = 7                 # retry a posting whose pay wasn't found after this long
DISCOVERY_BUDGET_SECONDS = 20 * 60   # stop auto-detecting after this; the rest happens next run
_START = time.monotonic()


def utcnow() -> str:
    return datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0).isoformat()


def load_json(p: Path, default):
    try:
        return json.loads(p.read_text())
    except Exception:
        return default


def save_json(p: Path, obj) -> None:
    p.write_text(json.dumps(obj, indent=1, sort_keys=True))


def load_config():
    settings = yaml.safe_load((CFG / "settings.yml").read_text())
    emp = yaml.safe_load((CFG / "employers.yml").read_text())
    sources = [dict(e, kind="employer") for e in emp.get("employers", [])]
    sources += [dict(s, kind="sweep") for s in emp.get("sweeps", [])]
    h = settings.get("http", {})
    http.configure(h.get("timeout_seconds", 25), h.get("delay_between_requests_seconds", 1.0),
                   h.get("user_agent", "nerc-job-watch"))
    return settings, sources


def resolve(src: dict, cache: dict, force: bool = False) -> tuple[dict | None, str]:
    """For type:auto, find (or reuse) the real adapter config."""
    if src["type"] != "auto":
        return src, ""
    c = cache.get(src["name"])
    fresh = c and c.get("cfg") and \
        datetime.fromisoformat(c["at"]) > datetime.fromisoformat(utcnow()) - timedelta(days=RESOLVE_DAYS)
    if c and not force and (fresh or (c.get("cfg") is None and
                                      datetime.fromisoformat(c["at"]) >
                                      datetime.fromisoformat(utcnow()) - timedelta(days=3))):
        cfg = c.get("cfg")
    else:
        if time.monotonic() - _START > DISCOVERY_BUDGET_SECONDS and not force:
            return None, "deferred to the next run (time budget used up)"
        cfg = discover(src)
        cache[src["name"]] = {"cfg": cfg, "at": utcnow()}
        save_json(DATA / "resolved_sources.json", cache)   # keep progress if the run is cut short
    if not cfg:
        return None, "could not find a job board automatically"
    merged = dict(src, **cfg)
    desc = ", ".join(f"{k}={v}" for k, v in cfg.items())
    return merged, f"auto-detected: {desc}"


def fetch_source(src: dict) -> list[Job]:
    fn = ADAPTERS.get(src["type"])
    if not fn:
        raise SourceError(f"unknown type '{src['type']}'")
    return fn(src, QUERIES)


def collect(settings, sources, resolved_cache, only: str | None = None, log=print,
            known: dict | None = None):
    rf = RoleFilter(settings["roles"])
    health_prev = {h["name"]: h for h in load_json(DATA / "health.json", [])}
    matched: list[tuple[Job, dict]] = []
    health, ok_sources = [], set()
    for src in sources:
        if only and only.lower() not in src["name"].lower():
            continue
        h = {"name": src["name"], "type": src["type"], "status": "ok", "fetched": 0,
             "matched": 0, "last_ok": health_prev.get(src["name"], {}).get("last_ok", "")}
        try:
            cfg, note = resolve(src, resolved_cache)
            if cfg is None:
                deferred = note.startswith("deferred")
                h.update(status="skipped" if deferred else "not found",
                         error=note if deferred else
                         "no job board found automatically; its jobs may still show up through the "
                         "Get Into Energy or GovernmentJobs sweeps. To add it by hand, see README.")
                health.append(h)
                log(f"  ?  {src['name']}: {note}")
                continue
            if note:
                h["resolved"] = note
                h["type"] = f"auto -> {cfg['type']}"
            jobs = fetch_source(cfg)
            last = resolved_cache.get(src["name"], {}).get("at", "2000-01-01T00:00:00")
            stale = datetime.fromisoformat(last) < datetime.fromisoformat(utcnow()) - timedelta(days=2)
            if not jobs and src["type"] == "auto" and stale:
                # stale detection? try once more from scratch
                cfg, note = resolve(src, resolved_cache, force=True)
                if cfg:
                    h["resolved"] = note
                    jobs = fetch_source(cfg)
            h["fetched"] = len(jobs)
            keep = []
            for j in jobs:
                why = rf.why(j.title, bool(src.get("grid_only")))
                if why:
                    j.extra["matched"] = why
                    keep.append(j)
            h["matched"] = len(keep)
            h["last_ok"] = utcnow()
            ok_sources.add(src["name"])
            matched += [(j, src) for j in keep]
            log(f"  ok {src['name']}: {len(jobs)} read, {len(keep)} match")
        except Skipped as e:
            h.update(status="skipped", error=str(e))
            log(f"  -  {src['name']}: skipped ({e})")
        except SourceError as e:
            h.update(status="error", error=str(e)[:300])
            log(f"  !! {src['name']}: {e}")
            if src["type"] == "auto":         # board may have moved: re-detect on a later run
                c = resolved_cache.get(src["name"], {})
                if c and datetime.fromisoformat(c.get("at", "2000-01-01T00:00:00")) < \
                        datetime.fromisoformat(utcnow()) - timedelta(days=2):
                    resolved_cache.pop(src["name"], None)
        except Exception as e:  # noqa: BLE001
            h.update(status="error", error=f"{type(e).__name__}: {e}"[:300])
            log(f"  !! {src['name']}: unexpected {type(e).__name__}: {e}")
            traceback.print_exc()
        health.append(h)

    # Fill in locations from job pages where list views lacked them (bounded per run).
    budget = MAX_DETAIL_FETCHES
    for j, _ in matched:
        if budget and (j.extra.get("needs_detail") or not j.location):
            enrich_from_detail(j)
            budget -= 1

    # Pay: open each matching job's posting once (results are kept in data/jobs.json).
    known = known or {}
    recheck_before = (datetime.fromisoformat(utcnow()) - timedelta(days=PAY_RECHECK_DAYS)).isoformat()
    def needs_lookup(j):
        prev = known.get(j.id, {})
        if prev.get("detail_v", 0) < DETAIL_VERSION:
            return True
        return not prev.get("pay") and prev.get("pay_checked", "") < recheck_before

    todo = [j for j, _ in matched if needs_lookup(j)]
    todo.sort(key=lambda j: j.id in known)          # brand-new jobs first
    found = 0
    for j in todo[:MAX_PAY_LOOKUPS]:
        pay, text = details.lookup(j)
        j.extra["pay"], j.extra["pay_checked"] = pay or {}, utcnow()
        j.extra["cert"] = classify_cert(j.title, text)
        found += bool(pay)
    for j, _ in matched:                             # title-only cert guess until the posting is read
        if "cert" not in j.extra and not known.get(j.id, {}).get("cert"):
            j.extra["cert_guess"] = classify_cert(j.title, "")
    if todo:
        log(f"  details: opened {min(len(todo), MAX_PAY_LOOKUPS)} postings, found pay on {found}"
            + (f" ({len(todo) - MAX_PAY_LOOKUPS} left for later runs)" if len(todo) > MAX_PAY_LOOKUPS
               else ""))
    browser.close()
    # The same job can arrive from an employer board and from a sweep: keep the first one seen.
    seen_titles, unique = set(), []
    for j, src in matched:
        key = (re.sub(r"\W+", " ", j.title.lower()).strip(), j.location.split(",")[0].lower())
        if src.get("kind") == "sweep" and key in seen_titles:
            continue
        seen_titles.add(key)
        unique.append((j, src))
    return unique, health, ok_sources


def run(dry_run: bool = False, only: str | None = None) -> int:
    settings, sources = load_config()
    DATA.mkdir(exist_ok=True)
    DOCS.mkdir(exist_ok=True)
    resolved_cache = load_json(DATA / "resolved_sources.json", {})
    state = load_json(DATA / "jobs.json", {"jobs": {}, "runs": 0})
    first_run = state.get("runs", 0) == 0
    now = utcnow()
    print(f"Run at {now} UTC ({'first run' if first_run else 'run #' + str(state['runs'] + 1)})")

    matched, health, ok_sources = collect(settings, sources, resolved_cache, only,
                                          known=state["jobs"])
    geo = Geo(DATA / "geocache.json", DATA / "ski_areas.csv", settings.get("ski", {}))

    seen_now, new_jobs = set(), []
    for j, src in matched:
        d = j.to_dict()
        gi = geo.annotate(d["location"])
        if settings.get("us_only", True) and gi.get("non_us"):
            continue
        d["geo"] = gi
        d["matched"] = j.extra.get("matched", "")
        d["source_name"] = src["name"]
        if "pay_checked" in j.extra:
            d.update(pay=j.extra["pay"].get("pay", ""), pay_min=j.extra["pay"].get("pay_min"),
                     pay_max=j.extra["pay"].get("pay_max"), pay_checked=j.extra["pay_checked"],
                     cert=j.extra["cert"], detail_v=DETAIL_VERSION)
        cert_guess = j.extra.get("cert_guess")
        d.pop("extra", None)
        prev = state["jobs"].get(d["id"])
        if prev and "pay_checked" not in d:
            for k in ("pay", "pay_min", "pay_max", "pay_checked", "cert", "detail_v"):
                if k in prev:
                    d[k] = prev[k]
        if "cert" not in d and cert_guess:
            d["cert"] = cert_guess
        if prev:
            d["first_seen"] = prev["first_seen"]
            if not d["location"] and prev.get("location"):
                d["location"], d["geo"] = prev["location"], prev.get("geo", gi)
        else:
            d["first_seen"] = now
            new_jobs.append(d)
        d["last_seen"], d["active"] = now, True
        state["jobs"][d["id"]] = d
        seen_now.add(d["id"])

    # Close jobs that vanished from boards we read successfully this run; prune old closed ones.
    cutoff = (datetime.fromisoformat(now) -
              timedelta(days=settings.get("keep_closed_days", 14))).isoformat()
    for jid, d in list(state["jobs"].items()):
        if jid in seen_now:
            continue
        if d.get("source_name") in ok_sources and not only:
            d["active"] = False
        if not d["active"] and d["last_seen"] < cutoff:
            del state["jobs"][jid]
    geo.save()

    # ---- alerts ----
    a = settings.get("alerts", {})
    is_ski = lambda d: d["geo"].get("ski_friendly", False)  # noqa: E731
    results = []
    if new_jobs and not dry_run and not only:
        if first_run and a.get("first_run_summary_only", True):
            ski_n = sum(1 for d in new_jobs if is_ski(d))
            note = (f"Job watch is running. Found {len(new_jobs)} open control-room jobs "
                    f"({ski_n} ski-friendly). From now on you'll only hear about new ones.")
            if a.get("email", {}).get("enabled", True):
                results.append(notify.send_email("Job watch is live: current openings",
                                                 [d for d in new_jobs if is_ski(d)] or new_jobs,
                                                 note + " Ski-friendly openings below."))
            if a.get("push", {}).get("enabled", True):
                results.append(notify.send_push(new_jobs, 0, summary_note=note[:120]))
        else:
            em, pu = a.get("email", {}), a.get("push", {})
            ej = [d for d in new_jobs if is_ski(d) or not em.get("only_ski_friendly")]
            pj = [d for d in new_jobs if is_ski(d) or not pu.get("only_ski_friendly")]
            if em.get("enabled", True) and ej:
                ski_n = sum(1 for d in ej if is_ski(d))
                subj = (f"{len(ej)} new control-room job{'s' if len(ej) > 1 else ''}"
                        + (f" ({ski_n} ski-friendly)" if ski_n else ""))
                results.append(notify.send_email(subj, ej))
            if pu.get("enabled", True) and pj:
                results.append(notify.send_push(pj, int(pu.get("max_individual", 5))))
    for r in results:
        print("  alert:", r)

    # ---- outputs ----
    if not only:
        state["runs"] = state.get("runs", 0) + 1
        state["last_run"] = now
        save_json(DATA / "jobs.json", state)
        save_json(DATA / "resolved_sources.json", resolved_cache)
        save_json(DATA / "health.json", health)
        jobs = list(state["jobs"].values())
        max_h = float(settings.get("ski", {}).get("max_drive_hours", 3))
        report.write_dashboard(DOCS / "index.html", jobs, health, now, max_h,
                               str(settings.get("ski", {}).get("min_size", "S")).upper())
        report.write_markdown(ROOT / "JOBS.md", jobs, health, now, max_h)
        report.write_csv(DATA / "jobs.csv", jobs)
    ok = sum(1 for h in health if h["status"] == "ok")
    print(f"Done: {ok}/{len(health)} boards OK, {len(seen_now)} matching jobs, "
          f"{len(new_jobs)} new.")
    return 0


def test(name: str) -> int:
    settings, sources = load_config()
    resolved_cache = load_json(DATA / "resolved_sources.json", {})
    matched, health, _ = collect(settings, sources, resolved_cache, only=name)
    if not health:
        print(f"No employer or sweep named like '{name}'.")
        return 1
    geo = Geo(DATA / "geocache.json", DATA / "ski_areas.csv", settings.get("ski", {}))
    for j, _ in matched:
        g = geo.annotate(j.location)
        ski = f"~{g['ski_hours']} h to {g['nearest_ski']}" if "ski_hours" in g else "ski ?"
        print(f"- {j.title} | {j.location} | {ski}\n  {j.url}")
    for h in health:
        print(json.dumps(h, indent=1))
    return 0


def rediscover() -> int:
    _, sources = load_config()
    cache = load_json(DATA / "resolved_sources.json", {})
    for src in sources:
        if src["type"] == "auto":
            cfg, note = resolve(src, cache, force=True)
            print(f"{src['name']}: {note}")
    save_json(DATA / "resolved_sources.json", cache)
    return 0


def cli(argv=None) -> int:
    p = argparse.ArgumentParser(prog="jobwatch")
    sub = p.add_subparsers(dest="cmd")
    r = sub.add_parser("run")
    r.add_argument("--dry-run", action="store_true", help="no alerts")
    t = sub.add_parser("test")
    t.add_argument("name")
    sub.add_parser("discover")
    a = p.parse_args(argv)
    if a.cmd == "test":
        return test(a.name)
    if a.cmd == "discover":
        return rediscover()
    return run(dry_run=getattr(a, "dry_run", False))


if __name__ == "__main__":
    sys.exit(cli())
