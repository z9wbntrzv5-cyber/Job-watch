"""Read what a posting says about NERC System Operator certification.

status values:
  required   - must already hold a NERC certification to be hired
  obtain     - get certified after hire (often "within N months")
  preferred  - certification preferred / a plus, not required
  trainee    - trainee / development / apprentice role (title says so, text says nothing firmer)
  ""         - the posting doesn't mention NERC certification
"""
from __future__ import annotations

import re

CREDS = [  # (code, pattern) - case-sensitive patterns on purpose ("TO" vs the word "to")
    ("RC", re.compile(r"Reliability Coordinat\w*|\bRC\b")),
    ("BT", re.compile(r"Balancing,? Interchange,? (?:and|&) Transmission|\bBT\b|\bBIT\b")),
    ("BI", re.compile(r"Balancing (?:and|&) Interchange(?!,? (?:and|&) Transmission)|\bBI\b")),
    ("TO", re.compile(r"Transmission Operator|\(TO\)|\bTO\b(?=[ -]?(?:level|certif|credential))|"
                      r"(?:(?<=, )|(?<=or )|(?<=/)|(?<=\())TO\b(?=\s*(?:[),/]|or\b|and\b))")),
]
TRAINEE_TITLE = re.compile(r"\b(trainee|apprentice|in[- ]training|development program|"
                           r"entry[- ]level|oit|associate)\b", re.I)
CERTIFIED_TITLE = re.compile(r"\bnerc[- ]certified\b|\bcertified (?:system )?operator\b", re.I)
NUMWORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
            "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "eighteen": 18,
            "twenty-four": 24, "twenty four": 24, "a": 1, "an": 1}
WITHIN = re.compile(r"within\s+(?:the\s+first\s+)?(?:(\d+)|(" + "|".join(NUMWORDS) +
                    r"))\s*(?:\(\d+\)\s*)?(months?|years?|weeks?|days?)", re.I)
OBTAIN = re.compile(r"\b(obtain|acquire|achieve|attain|earn|pass|secure|become)\w*\b|"
                    r"\bafter hire\b|\bupon hire\b|\bwithin\b", re.I)
REQUIRED = re.compile(r"\b(required|must (?:possess|hold|have)|requires|mandatory)\b", re.I)
CURRENT = re.compile(r"\b(current|active|valid|existing)\b", re.I)
PREFERRED = re.compile(r"\b(preferred|desired|desirable|a plus|is a plus|advantage|ideal)\b", re.I)


def _cert_sentences(text: str) -> list[str]:
    out = []
    for s in re.split(r"(?<=[.;!?])\s+|\n+|•|\u2022|\s\+\s", text):
        if re.search(r"\bNERC\b", s, re.I) and re.search(r"certif|credential", s, re.I):
            out.append(s.strip())
        elif re.search(r"(Reliability Coordinator|Transmission Operator|Balancing)[^.]{0,40}"
                       r"certif", s, re.I):
            out.append(s.strip())
    return out


def _months(sentence: str) -> int | None:
    m = WITHIN.search(sentence)
    if not m:
        return None
    n = int(m.group(1)) if m.group(1) else NUMWORDS[m.group(2).lower()]
    unit = m.group(3).lower()
    return n * 12 if unit.startswith("year") else n if unit.startswith("month") else \
        max(1, round(n / 4.3)) if unit.startswith("week") else max(1, round(n / 30))


def classify(title: str, text: str) -> dict:
    sentences = _cert_sentences(text or "")
    creds = []
    for code, rx in CREDS:
        if any(rx.search(s) for s in sentences) and code not in creds:
            creds.append(code)
    trainee_title = bool(TRAINEE_TITLE.search(title or ""))
    status, months = "", None
    req_strong = req_weak = obtain = pref = False
    for s in sentences:
        mo = _months(s)
        if OBTAIN.search(s) and (mo or re.search(r"obtain|acquire|achieve|attain|earn|pass", s, re.I)):
            obtain = True
            months = months or mo
        elif REQUIRED.search(s):
            if CURRENT.search(s):
                req_strong = True
            else:
                req_weak = True
        elif PREFERRED.search(s):
            pref = True
    if req_strong and not trainee_title:
        status = "required"
    elif obtain:
        status = "obtain"
    elif req_weak and not trainee_title:
        status = "required"
    elif pref:
        status = "preferred"
    elif trainee_title:
        status = "trainee"
    elif CERTIFIED_TITLE.search(title or ""):
        status = "required"
    return {"status": status, "creds": creds, "months": months, "label": label(status, creds, months)}


def label(status: str, creds: list[str], months: int | None) -> str:
    c = f" ({'/'.join(creds)})" if creds else ""
    if status == "required":
        return f"NERC cert required{c}"
    if status == "obtain":
        return f"Get NERC cert{c} within {months} mo" if months else f"Get NERC cert{c} after hire"
    if status == "preferred":
        return f"NERC cert preferred{c}"
    if status == "trainee":
        return "Trainee role"
    return ""
