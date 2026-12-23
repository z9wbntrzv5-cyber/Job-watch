"""Alerts: email (any SMTP server, e.g. Gmail with an app password) and ntfy.sh phone push."""
from __future__ import annotations

import html
import os
import smtplib
import ssl
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

import requests


def _ski_line(j: dict) -> str:
    g = j.get("geo", {})
    if "ski_hours" not in g:
        return "ski distance unknown (location not recognized)"
    flag = "SKI-FRIENDLY" if g.get("ski_friendly") else "not ski-friendly"
    size = {"S": "small", "M": "medium", "L": "large", "XL": "XL"}.get(g.get("nearest_size", ""), "")
    cert = (j.get("cert") or {}).get("label", "")
    return (f"{flag}: ~{g['ski_hours']} h to {g['nearest_ski']}" + (f" ({size})" if size else "")
            + (f" | {cert}" if cert else ""))


def _ascii(s: str) -> str:
    return s.encode("ascii", "ignore").decode()


def dashboard_url() -> str:
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if "/" in repo:
        owner, name = repo.split("/", 1)
        return os.environ.get("DASHBOARD_URL") or f"https://{owner}.github.io/{name}/"
    return os.environ.get("DASHBOARD_URL", "")


# ---------- email ----------
def send_email(subject: str, jobs: list[dict], note: str = "") -> str:
    user, pw, to = (os.environ.get(k) for k in ("SMTP_USER", "SMTP_PASS", "EMAIL_TO"))
    if not (user and pw and to):
        return "email skipped (SMTP_USER / SMTP_PASS / EMAIL_TO not set)"
    host = os.environ.get("SMTP_HOST", "smtp.gmail.com")
    port = int(os.environ.get("SMTP_PORT", "465"))
    jobs = sorted(jobs, key=lambda j: (not j.get("geo", {}).get("ski_friendly", False),
                                       j.get("geo", {}).get("ski_hours", 99)))
    rows = []
    for j in jobs:
        g = j.get("geo", {})
        badge = ('<span style="background:#1d6fb8;color:#fff;padding:1px 6px;border-radius:8px;'
                 'font-size:12px">ski ~%sh</span> ' % g["ski_hours"]) if g.get("ski_friendly") else ""
        rows.append(
            f'<tr><td style="padding:8px 4px;border-bottom:1px solid #ddd">{badge}'
            f'<a href="{html.escape(j["url"])}"><b>{html.escape(j["title"])}</b></a><br>'
            f'{html.escape(j["employer"])} &middot; {html.escape(j.get("location") or "?")}'
            + (f' &middot; <b>{html.escape(j["pay"])}</b>' if j.get("pay") else "") + '<br>'
            f'<span style="color:#666;font-size:13px">{html.escape(_ski_line(j))}</span></td></tr>')
    dash = dashboard_url()
    body = (f'<div style="font-family:Arial,sans-serif;max-width:680px">'
            f'<p>{html.escape(note)}</p><table style="border-collapse:collapse;width:100%">'
            f'{"".join(rows)}</table>'
            + (f'<p><a href="{dash}">Open the dashboard</a></p>' if dash else "") + "</div>")
    text = "\n\n".join(f"{j['title']} - {j['employer']} - {j.get('location', '')}"
                       f"{' - ' + j['pay'] if j.get('pay') else ''}\n"
                       f"{_ski_line(j)}\n{j['url']}" for j in jobs)
    msg = MIMEMultipart("alternative")
    msg["Subject"], msg["From"], msg["To"] = subject, user, to
    msg.attach(MIMEText((note + "\n\n" + text).strip(), "plain"))
    msg.attach(MIMEText(body, "html"))
    try:
        if port == 465:
            with smtplib.SMTP_SSL(host, port, context=ssl.create_default_context(),
                                  timeout=30) as s:
                s.login(user, pw)
                s.sendmail(user, [a.strip() for a in to.split(",")], msg.as_string())
        else:
            with smtplib.SMTP(host, port, timeout=30) as s:
                s.starttls(context=ssl.create_default_context())
                s.login(user, pw)
                s.sendmail(user, [a.strip() for a in to.split(",")], msg.as_string())
        return f"email sent to {to} ({len(jobs)} jobs)"
    except Exception as e:  # noqa: BLE001
        return f"email FAILED: {e}"


# ---------- ntfy push ----------
def _push(title: str, message: str, click: str = "", tags: str = "zap") -> None:
    topic = os.environ["NTFY_TOPIC"]
    server = os.environ.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
    headers = {"Title": _ascii(title)[:200], "Tags": tags}
    if click:
        headers["Click"] = click
    token = os.environ.get("NTFY_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    requests.post(f"{server}/{topic}", data=message.encode("utf-8"), headers=headers,
                  timeout=20).raise_for_status()


def send_push(jobs: list[dict], max_individual: int, summary_note: str = "") -> str:
    if not os.environ.get("NTFY_TOPIC"):
        return "push skipped (NTFY_TOPIC not set)"
    try:
        if summary_note or len(jobs) > max_individual:
            ski = sum(1 for j in jobs if j.get("geo", {}).get("ski_friendly"))
            top = "\n".join(f"- {j['title']} ({j['employer']})" for j in jobs[:8])
            _push(summary_note or f"{len(jobs)} new control-room jobs ({ski} ski-friendly)",
                  top or "Open the dashboard for details.", dashboard_url(), "zap")
        else:
            for j in jobs:
                tags = "skier,zap" if j.get("geo", {}).get("ski_friendly") else "zap"
                _push(f"{j['title']} - {j['employer']}",
                      f"{j.get('location') or '?'}" + (f" - {j['pay']}" if j.get("pay") else "")
                      + f"\n{_ski_line(j)}", j["url"], tags)
        return f"push sent ({len(jobs)} jobs)"
    except Exception as e:  # noqa: BLE001
        return f"push FAILED: {e}"
