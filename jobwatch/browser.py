"""A real (headless) Chromium for career sites that turn away plain HTTP clients
(Workday, UKG/UltiPro, iCIMS, JavaScript-only pages). Started once per run, only if needed."""
from __future__ import annotations

import json
import os
import re

from .http import BROWSER_UA

_state: dict = {}

JS_LINKS = r"""() => Array.from(document.querySelectorAll('a[href]')).map(a => {
  const p = a.parentElement;
  const c = (p && p.closest('li, tr, article, [class*="job"], [class*="Job"], [class*="result"],'
            + ' [class*="card"], [class*="item"], [class*="opportunit"], [class*="posting"]')) || p;
  return {href: a.href, text: (a.innerText || a.textContent || '').replace(/\s+/g, ' ').trim(),
          ctx: (c ? (c.innerText || '') : '').replace(/\s+/g, ' ').slice(0, 600)};
})"""

JS_FETCH = r"""async ([url, method, body]) => {
  const headers = {'Accept': 'application/json'};
  if (body !== null) headers['Content-Type'] = 'application/json';
  const m = document.cookie.match(/CALYPSO_CSRF_TOKEN=([^;]+)/);
  if (m) headers['X-CALYPSO-CSRF-TOKEN'] = m[1];
  const r = await fetch(url, {method, headers, credentials: 'include',
                              body: body === null ? undefined : JSON.stringify(body)});
  return {status: r.status, text: await r.text()};
}"""


def available() -> bool:
    try:
        import playwright  # noqa: F401
        return True
    except ImportError:
        return False


def _page():
    if "page" in _state:
        return _state["page"]
    from playwright.sync_api import sync_playwright
    pw = sync_playwright().start()
    kw = {"headless": True, "args": ["--disable-blink-features=AutomationControlled"]}
    if os.environ.get("JOBWATCH_CHROME"):
        kw["executable_path"] = os.environ["JOBWATCH_CHROME"]
    br = pw.chromium.launch(**kw)
    ctx = br.new_context(user_agent=BROWSER_UA, locale="en-US",
                         viewport={"width": 1280, "height": 900})
    page = ctx.new_page()
    page.set_default_timeout(30000)
    _state.update(pw=pw, browser=br, ctx=ctx, page=page)
    return page


def close() -> None:
    for key in ("browser", "pw"):
        obj = _state.get(key)
        try:
            obj and (obj.close() if key == "browser" else obj.stop())
        except Exception:
            pass
    _state.clear()


def _goto(url: str, wait_ms: int = 2500) -> None:
    page = _page()
    try:
        page.goto(url, wait_until="networkidle", timeout=45000)
    except Exception:
        pass                               # slow trackers; the content is usually there
    page.wait_for_timeout(wait_ms)


def goto_capture(url: str, match) -> list:
    """Open a page and collect the JSON responses whose (url, method) satisfy match()."""
    page = _page()
    bodies: list = []

    def on_resp(r):
        try:
            if match(r.url, r.request.method):
                bodies.append(r.json())
        except Exception:
            pass

    page.on("response", on_resp)
    try:
        _goto(url)
    finally:
        page.remove_listener("response", on_resp)
    return bodies


def fetch_json(url: str, method: str = "POST", body=None):
    """Call an API from inside the current page (same cookies and browser fingerprint)."""
    try:
        res = _page().evaluate(JS_FETCH, [url, method, body])
        return res["status"], json.loads(res["text"]) if res["text"] else None
    except Exception:
        return 0, None


def links(url: str, pattern: str, more_button: str | None = r"(load|view|show|see) more|^more$",
          max_clicks: int = 15) -> list[dict]:
    """Open a page, press its 'load more' button until it's gone, return matching links."""
    page = _page()
    _goto(url)
    if more_button:
        rx = re.compile(more_button, re.I)
        for _ in range(max_clicks):
            try:
                btn = page.get_by_role("button", name=rx).first
                if not btn.count() or not btn.is_visible():
                    break
                btn.click()
                page.wait_for_timeout(1800)
            except Exception:
                break
    try:
        rows = page.evaluate(JS_LINKS)
    except Exception:
        return []
    rx = re.compile(pattern)
    seen, out = set(), []
    for r in rows:
        if rx.search(r["href"]) and r["href"] not in seen and len(r["text"]) >= 3:
            seen.add(r["href"])
            out.append(r)
    return out


def html(url: str) -> tuple[str, str]:
    """Rendered HTML after JavaScript has run: (final_url, html)."""
    page = _page()
    _goto(url)
    return page.url, page.content()
