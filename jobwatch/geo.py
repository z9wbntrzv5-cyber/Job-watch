"""Turn job location text into coordinates and measure the drive to the nearest ski area."""
from __future__ import annotations

import csv
import json
import math
import re
from pathlib import Path

from . import http
from .sources.html_sources import US_STATES

NAME_TO_ABBR = {v.lower(): k for k, v in US_STATES.items()}
ABBRS = "|".join(US_STATES)
FULLS = "|".join(sorted((re.escape(v) for v in US_STATES.values()), key=len, reverse=True))

PATTERNS = [
    # Workday style: US-Indianapolis-IN / USA-Carmel-IN
    re.compile(rf"\bUSA?\s*-\s*([A-Za-z .'-]+?)\s*-\s*({ABBRS})\b"),
    # iCIMS style: US-CO-Denver
    re.compile(rf"\bUSA?\s*-\s*({ABBRS})\s*-\s*([A-Za-z .'-]+)"),
    # City, ST  /  City, State Name
    re.compile(rf"([A-Z][A-Za-z.' -]{{1,40}}?),\s*({ABBRS})\b(?![a-z])"),
    re.compile(rf"([A-Z][A-Za-z.' -]{{1,40}}?),\s*({FULLS})\b", re.I),
]
NON_US = re.compile(
    r"\b(canada|ontario|alberta|british columbia|quebec|manitoba|united kingdom|england|scotland|"
    r"wales|ireland|mexico|india|philippines|brazil|chile|argentina|colombia|spain|germany|"
    r"france|netherlands|australia|singapore|china|japan|vietnam|el salvador|panama|"
    r"dominican republic|bulgaria|jordan|uk)\b", re.I)
SIZES = ["S", "M", "L", "XL"]          # small local hill -> big destination resort
SIZE_NAMES = {"S": "Small", "M": "Medium", "L": "Large", "XL": "XL"}
REMOTE = re.compile(r"\b(remote|virtual|telecommute|work from home)\b", re.I)


def parse_places(text: str) -> list[tuple[str, str]]:
    """Return [(city, ST), ...] found in a location string."""
    found: list[tuple[str, str]] = []
    for chunk in re.split(r"\s*(?:\||;| / |\n)\s*", text or ""):
        hit = None
        for i, pat in enumerate(PATTERNS):
            m = pat.search(chunk)
            if not m:
                continue
            if i == 1:
                st, city = m.group(1), m.group(2)
            else:
                city, st = m.group(1), m.group(2)
            st = st.upper() if len(st) == 2 else NAME_TO_ABBR.get(st.lower(), "")
            city = re.sub(r"^(.*\d.*?[,.]\s*)", "", city).strip(" .-")  # drop street parts
            city = re.sub(r"\s+", " ", city).title()
            if st and city and len(city) > 1:
                hit = (city, st)
                break
        if hit and hit not in found:
            found.append(hit)
    return found


def is_non_us(text: str) -> bool:
    return bool(NON_US.search(text or "")) and not parse_places(text)


class Geo:
    def __init__(self, cache_path: Path, ski_csv: Path, ski_cfg: dict):
        self.cache_path = cache_path
        self.cache: dict = json.loads(cache_path.read_text()) if cache_path.exists() else {}
        with open(ski_csv, newline="") as f:
            self.ski = [(r["name"], r["state"], float(r["lat"]), float(r["lon"]),
                         (r.get("size") or "S").strip().upper())
                        for r in csv.DictReader(f)]
        self.max_h = float(ski_cfg.get("max_drive_hours", 3))
        self.road = float(ski_cfg.get("road_factor", 1.3))
        self.mph = float(ski_cfg.get("avg_mph", 55))
        ms = str(ski_cfg.get("min_size", "S")).strip().upper()
        self.min_size = ms if ms in SIZES else "S"
        self.lookups = 0

    def save(self) -> None:
        self.cache_path.write_text(json.dumps(self.cache, indent=1, sort_keys=True))

    # ---- geocoding (Open-Meteo first, Nominatim as backup; both free, no key) ----
    def locate(self, city: str, st: str) -> tuple[float, float] | None:
        key = f"{city}|{st}"
        if key in self.cache:
            v = self.cache[key]
            return tuple(v) if v else None
        if self.lookups >= 150:          # spread big first runs over several runs
            return None
        self.lookups += 1
        coords, answered = None, False
        try:
            r = http.get("https://geocoding-api.open-meteo.com/v1/search",
                         params={"name": city, "count": 20, "country_code": "US",
                                 "language": "en", "format": "json"})
            answered = True
            state_name = US_STATES[st].lower()
            for res in r.json().get("results", []) or []:
                if (res.get("admin1") or "").lower() == state_name:
                    coords = (res["latitude"], res["longitude"])
                    break
        except Exception:
            pass
        if coords is None:
            try:
                r = http.get("https://nominatim.openstreetmap.org/search",
                             params={"city": city, "state": US_STATES[st], "country": "USA",
                                     "format": "json", "limit": 1})
                res = r.json()
                answered = True
                if res:
                    coords = (float(res[0]["lat"]), float(res[0]["lon"]))
            except Exception:
                pass
        if coords or answered:          # don't remember failures caused by network errors
            self.cache[key] = list(coords) if coords else None
        return coords

    # ---- ski distance ----
    @staticmethod
    def miles(a, b) -> float:
        lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
        h = math.sin((lat2 - lat1) / 2) ** 2 + \
            math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
        return 3958.8 * 2 * math.asin(math.sqrt(h))

    def ski_info(self, coords) -> dict:
        dists = sorted((self.miles(coords, (lat, lon)), n, st, size)
                       for n, st, lat, lon, size in self.ski)
        hours = lambda mi: round(mi * self.road / self.mph, 1)  # noqa: E731
        by_size = {}
        for tier in SIZES:                     # nearest mountain of this size or bigger
            ok = SIZES[SIZES.index(tier):]
            hit = next(((d, n, st, sz) for d, n, st, sz in dists if sz in ok), None)
            if hit:
                by_size[tier] = {"name": f"{hit[1]} ({hit[2]})", "size": hit[3],
                                 "hours": hours(hit[0]), "miles": round(hit[0])}
        main = by_size.get(self.min_size) or by_size["S"]
        ok = SIZES[SIZES.index(self.min_size):]
        in_range = [f"{n} ({st}, {sz})" for d, n, st, sz in dists
                    if sz in ok and hours(d) <= self.max_h]
        return {"nearest_ski": main["name"], "nearest_size": main["size"],
                "ski_miles": main["miles"], "ski_hours": main["hours"],
                "ski_friendly": main["hours"] <= self.max_h, "by_size": by_size,
                "ski_count_in_range": len(in_range), "ski_in_range": in_range[:8]}

    def annotate(self, location: str) -> dict:
        """Best (closest-to-skiing) place among the job's listed locations."""
        info = {"places": [], "remote": bool(REMOTE.search(location or "")),
                "non_us": is_non_us(location)}
        best = None
        for city, st in parse_places(location):
            c = self.locate(city, st)
            info["places"].append(f"{city}, {st}")
            if not c:
                continue
            s = self.ski_info(c) | {"lat": round(c[0], 4), "lon": round(c[1], 4),
                                    "place": f"{city}, {st}"}
            if best is None or s["ski_hours"] < best["ski_hours"]:
                best = s
        if best:
            info.update(best)
        return info
