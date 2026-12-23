"""Find the pay or pay range in a job description, and turn it into comparable yearly numbers."""
from __future__ import annotations

import re

HOURS_PER_YEAR = 2080
NUM = r"\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?(?:\s?[kK]\b)?"
UNIT = (r"(?:\s*(?:/|per|an|a|USD)?\s*"
        r"(?P<unit>hour(?:ly)?|hr|year(?:ly)?|yr|annual(?:ly)?|annum|month(?:ly)?|mo\b|"
        r"bi-?weekly|week(?:ly)?|wk))?")
SEP = r"\s*(?:-|–|—|to|and)\s*(?:USD\s*)?"
RANGE = re.compile(rf"\$\s?(?P<a>{NUM})(?:\s*USD)?{SEP}\$?\s?(?P<b>{NUM}){UNIT}", re.I)
SINGLE = re.compile(rf"\$\s?(?P<a>{NUM}){UNIT}", re.I)
# "Wage: 103150 to 170200", "Salary3,319.68 Month" (no dollar sign)
BARE = re.compile(rf"\b(?:wage|salary|pay(?:\s*range)?|compensation)\s*:?\s*(?P<a>\d[\d,]{{3,}}(?:\.\d{{1,2}})?)"
                  rf"(?:{SEP}(?P<b>\d[\d,]{{3,}}(?:\.\d{{1,2}})?))?{UNIT}", re.I)
PAY_WORDS = re.compile(r"pay|salary|wage|rate|compensation|range|hourly|annual|starting|base|earn",
                       re.I)
NOT_PAY_AFTER = re.compile(r"^\W{0,3}(?:in\s+)?(?:billion|million|thousand|sign[- ]?on|bonus|"
                           r"relocation|stipend|tuition|reimburse|deductible|per\s+(?:month\s+)?premium)",
                           re.I)
NOT_PAY_BEFORE = re.compile(r"(bonus|sign[- ]?on|relocation|stipend|tuition|reimburse\w*|"
                            r"deductible|award|budget|revenue|market|billion|million|cost)"
                            r"(?:\s+(?:assistance|of|up\s+to|is|totaling|amount))*\s*:?\s*$", re.I)


def _num(s: str) -> float:
    s = s.replace(",", "").replace(" ", "")
    if s[-1:].lower() == "k":
        return float(s[:-1]) * 1000
    return float(s)


def _period(unit: str | None, value: float, context: str) -> str | None:
    u = (unit or "").lower()
    if u.startswith(("hour", "hr")):
        return "hr"
    if u.startswith(("year", "yr", "annual", "annum")):
        return "yr"
    if u.startswith("bi"):
        return "biweekly"
    if u.startswith(("week", "wk")):
        return "wk"
    if u.startswith(("month", "mo")):
        return "mo"
    c = context.lower()
    if re.search(r"bi-?weekly", c):
        return "biweekly"
    if re.search(r"\bmonth", c):
        return "mo"
    if re.search(r"hourly|per hour|an hour", c) and value < 300:
        return "hr"
    if 10 <= value < 300:
        return "hr"
    if value >= 15000:
        return "yr"
    return None


FACTOR = {"hr": HOURS_PER_YEAR, "yr": 1, "mo": 12, "wk": 52, "biweekly": 26}


def _fmt(v: float, period: str) -> str:
    if period == "hr":
        return f"${v:,.2f}"
    return f"${v:,.0f}" if v >= 1000 else f"${v:,.2f}"


def _plausible(annual: float) -> bool:
    return 20_000 <= annual <= 1_000_000


def parse_pay(text: str) -> dict | None:
    """Return {"pay": display text, "pay_min": yearly, "pay_max": yearly} or None."""
    if not text:
        return None
    text = re.sub(r"\s+", " ", text)
    candidates = []
    for kind, rx in (("range", RANGE), ("bare", BARE), ("single", SINGLE)):
        for m in rx.finditer(text):
            before = text[max(0, m.start() - 90):m.start()]
            after = text[m.end():m.end() + 30]
            if NOT_PAY_AFTER.search(after) or NOT_PAY_BEFORE.search(before[-40:]):
                continue
            a = _num(m.group("a"))
            b = _num(m.group("b")) if m.groupdict().get("b") else None
            if b is not None and b < a:
                a, b = b, a
            period = _period(m.group("unit"), a, before[-50:] + " " + after)
            if not period:
                continue
            lo, hi = a * FACTOR[period], (b or a) * FACTOR[period]
            if not (_plausible(lo) and _plausible(hi)):
                continue
            keyword = bool(PAY_WORDS.search(before[-80:])) or bool(m.group("unit"))
            if kind == "single" and not keyword:
                continue
            score = (2 if b is not None else 0) + (2 if keyword else 0) - m.start() / 100000
            candidates.append((score, a, b, period, lo, hi))
    if not candidates:
        return None
    _, a, b, period, lo, hi = max(candidates, key=lambda c: c[0])
    label = {"hr": "/hr", "yr": "/yr", "mo": "/mo", "wk": "/wk", "biweekly": " biweekly"}[period]
    shown = _fmt(a, period) + (f"–{_fmt(b, period)}" if b is not None and b != a else "") + label
    if period not in ("yr",):
        k = f"~${lo / 1000:.0f}k" + (f"–{hi / 1000:.0f}k" if hi != lo else "") + "/yr"
        shown += f" ({k})"
    return {"pay": shown, "pay_min": round(lo), "pay_max": round(hi)}


def from_jsonld(salary) -> dict | None:
    """schema.org baseSalary (MonetaryAmount) -> same shape as parse_pay."""
    if not isinstance(salary, dict):
        return None
    val = salary.get("value", salary)
    if not isinstance(val, dict):
        try:
            val = {"value": float(val)}
        except (TypeError, ValueError):
            return None
    unit = str(val.get("unitText") or salary.get("unitText") or "").lower()
    lo = val.get("minValue", val.get("value"))
    hi = val.get("maxValue", lo)
    try:
        lo, hi = float(lo), float(hi)
    except (TypeError, ValueError):
        return None
    word = {"hour": "per hour", "year": "per year", "month": "per month", "week": "per week"}
    unit_txt = next((w for k, w in word.items() if k in unit), "")
    return parse_pay(f"Pay: ${lo:,.2f} to ${hi:,.2f} {unit_txt}" if hi != lo
                     else f"Pay: ${lo:,.2f} {unit_txt}")
