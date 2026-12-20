"""Ordinary Python source monitor (no AI).

Checks APPROVED official funder pages for meaningful changes:
- obeys robots.txt and a per-host minimum delay; identifies itself with a User-Agent
- extracts visible text, normalises it (whitespace, volatile tokens), hashes it
- unchanged pages are skipped (no re-analysis); changed pages create a snapshot for human review and
  flag linked opportunities for re-verification
"""
import hashlib
import re
import time
import urllib.robotparser
from datetime import timedelta
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from flask import current_app

from .extensions import db
from .models import FundingOpportunity, ResearchLog, ResearchSource, SourceSnapshot, utcnow

MAX_TEXT = 60_000
_VOLATILE = [
    re.compile(r"\b\d{1,2}:\d{2}(:\d{2})?\b"),                       # clock times
    re.compile(r"(?i)\b(csrf|nonce|token|session)[^\s]*"),             # tokens
    re.compile(r"(?i)cookie[s]? (settings|preferences|policy)[^.]*\."),  # cookie banners
    re.compile(r"©\s*\d{4}"),
]


def html_to_text(html):
    soup = BeautifulSoup(html or "", "html.parser")
    for tag in soup(["script", "style", "noscript", "svg", "iframe", "nav", "footer", "header", "form"]):
        tag.decompose()
    text = soup.get_text(" ")
    return " ".join(text.split())[:MAX_TEXT]


def normalise(text):
    for rx in _VOLATILE:
        text = rx.sub(" ", text)
    return " ".join(text.split()).lower()


def content_hash(text):
    return hashlib.sha256(normalise(text).encode("utf-8")).hexdigest()


_robots_cache = {}
_last_hit = {}


def robots_allowed(url, user_agent):
    p = urlparse(url)
    base = f"{p.scheme}://{p.netloc}"
    rp = _robots_cache.get(base)
    if rp is None:
        rp = urllib.robotparser.RobotFileParser()
        try:
            r = requests.get(base + "/robots.txt", timeout=10, headers={"User-Agent": user_agent})
            rp.parse(r.text.splitlines() if r.status_code == 200 else [])
        except requests.RequestException:
            rp.parse([])
        _robots_cache[base] = rp
    return rp.can_fetch(user_agent, url)


def _polite_wait(host, min_gap):
    last = _last_hit.get(host)
    if last is not None:
        wait = min_gap - (time.monotonic() - last)
        if wait > 0:
            time.sleep(wait)
    _last_hit[host] = time.monotonic()


def fetch(url):
    cfg = current_app.config
    ua = cfg["MONITOR_USER_AGENT"]
    if not robots_allowed(url, ua):
        return None, None, "blocked_by_robots"
    _polite_wait(urlparse(url).netloc, cfg["MONITOR_MIN_SECONDS_BETWEEN_SAME_HOST"])
    r = requests.get(url, timeout=cfg["MONITOR_TIMEOUT_SECONDS"], headers={"User-Agent": ua})
    if r.status_code == 429:
        return 429, None, "rate_limited"
    if r.status_code >= 400:
        return r.status_code, None, f"http_{r.status_code}"
    ctype = r.headers.get("content-type", "")
    if "html" not in ctype and "xml" not in ctype and "text" not in ctype:
        return r.status_code, None, "unsupported_content_type"
    return r.status_code, html_to_text(r.text), None


def check_source(src, fetcher=fetch):
    """fetcher(url) -> (http_status, text, error). Returns 'baseline'|'changed'|'unchanged'|error."""
    status, body, error = fetcher(src.url)
    src.last_checked_at = utcnow()
    if error:
        src.last_status = error
        src.consecutive_failures = (src.consecutive_failures or 0) + 1
        db.session.add(ResearchLog(source_id=src.id, level="warning", message=f"{src.url}: {error}"))
        return error
    h = content_hash(body)
    src.consecutive_failures = 0
    if h == src.last_hash:
        src.last_status = "unchanged"
        return "unchanged"
    first = src.last_hash is None
    src.last_hash = h
    src.last_changed_at = utcnow()
    src.last_status = "baseline" if first else "changed"
    db.session.add(SourceSnapshot(source=src, http_status=status, content_hash=h, text_content=body,
                                  changed=not first, reviewed=first))
    if not first:
        linked = []
        if src.opportunity_id:
            linked.append(db.session.get(FundingOpportunity, src.opportunity_id))
        if src.funder_id:
            linked += FundingOpportunity.query.filter_by(funder_id=src.funder_id).all()
        for o in {x.id: x for x in linked if x}.values():
            o.needs_reverification = True
        db.session.add(ResearchLog(source_id=src.id, message=f"Change detected on {src.url}; "
                                                             f"{len(linked)} opportunity(ies) flagged"))
    return "baseline" if first else "changed"


def due_sources(now=None):
    now = now or utcnow()
    out = []
    for s in ResearchSource.query.filter_by(approved=True, monitor_enabled=True).all():
        if s.last_checked_at is None or s.last_checked_at <= now - timedelta(hours=s.check_interval_hours):
            out.append(s)
    return out


def run_monitor(limit=50, fetcher=fetch):
    results = {}
    for s in due_sources()[:limit]:
        try:
            results[s.id] = check_source(s, fetcher)
        except requests.RequestException as e:
            s.last_status = f"error: {e.__class__.__name__}"
            s.consecutive_failures += 1
            results[s.id] = s.last_status
        db.session.commit()
    return results


def diff_latest(src, context=60):
    """Return a compact text diff between the last two snapshots."""
    import difflib
    snaps = src.snapshots.order_by(SourceSnapshot.fetched_at.desc()).limit(2).all()
    if len(snaps) < 2:
        return None
    new, old = snaps[0].text_content or "", snaps[1].text_content or ""
    sm = difflib.SequenceMatcher(None, old.split(), new.split())
    out = []
    ow, nw = old.split(), new.split()
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        out.append({"tag": tag, "old": " ".join(ow[max(0, i1 - 8):i2 + 8])[:600],
                    "new": " ".join(nw[max(0, j1 - 8):j2 + 8])[:600]})
        if len(out) >= context:
            break
    return out
