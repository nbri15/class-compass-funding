"""Hands-off publishing of grants that an AI check has confirmed on the funder's own page.

Only imports from the verification agent come here. A grant is published without a person only if it passes
every rule in hold_reasons(); anything else waits in Quick verify. The history always says the check was made
by AI, never by a person, and a record that a person has verified is never overwritten.
"""
from datetime import date
from urllib.parse import urlparse

from ..extensions import db
from ..models import ImportedRecord, Setting, VerificationRecord, utcnow
from ..security import audit
from . import importer

FIELDS = ["status_and_dates", "award_amounts", "eligibility", "applicant_types", "geography", "writing_policy"]


def enabled():
    return Setting.get("ai_auto_publish", "1") == "1"


def _host(url):
    return (urlparse(url or "").netloc or "").lower().removeprefix("www.")


def hold_reasons(payload, today=None):
    """Why this check is not good enough to publish without a person. Empty list = publish."""
    today = (today or date.today()).isoformat()
    p, out = payload, []
    if p.get("researcher_confidence") != "high":
        out.append("the AI was not fully sure")
    if p.get("status") not in ("open", "rolling", "upcoming"):
        out.append("not clearly open or upcoming")
    closing = (p.get("dates") or {}).get("closing")
    if closing and closing < today:
        out.append("closing date has passed")
    host = _host(p.get("official_source_url"))
    if not host or not any(_host(e.get("url")) == host and e.get("quote") for e in p.get("evidence") or []):
        out.append("no quote from the funder's page")
    if not p.get("eligible_applicant_types"):
        out.append("who can apply is unknown")
    return out


def _human_verified(o):
    last = next((v for v in o.verifications if v.accepted and v.outcome == "confirmed"), None)
    return bool(last and last.user_id)


def _take_newer(o, p):
    """The newer check wins: known values replace old ones, and dates are replaced as a set."""
    before = {c.name: getattr(o, c.name) for c in o.__table__.columns}
    rules = list(o.geo_rules)
    if (p.get("geography") or {}).get("areas"):
        o.geo_rules = []
    importer.apply_payload(o, p, only_unknown=False)
    if not o.geo_rules:
        o.geo_rules = rules
    dates = {"opening_date", "closing_date", "is_rolling", "date_notes"}
    for name, old in before.items():
        if name not in dates and importer.is_unknown(getattr(o, name)) and not importer.is_unknown(old):
            setattr(o, name, old)


def process(batch):
    """Approve a verification batch, then publish what passes. Returns (published, held)."""
    records = [r for r in batch.records if r.status == "pending"]
    importer.bulk_approve(records)
    published, held = [], []
    for r in records:
        o = r.resulting_opportunity
        if o is None:
            held.append((r.title, "needs a manual look"))
            continue
        if _human_verified(o):
            if o.open_conflicts:
                held.append((o.name, "differs from a record a person verified"))
            continue
        if r.status == "merged":
            _take_newer(o, r.payload)
        reasons = hold_reasons(r.payload)
        if not o.geo_rules:
            reasons.append("area not recognised")
        if reasons:
            held.append((o.name, "; ".join(reasons)))
            if o.publication_status == "published":  # a doubtful or closed grant comes off the site
                o.publication_status, o.last_checked_at = "draft", utcnow()
                if o.status not in ("closed", "discontinued"):
                    o.verification_status, o.needs_reverification = "disputed", True
                audit("opportunity.ai_withdrawn", o, {"batch": batch.id, "reasons": reasons},
                      actor="agent:verification")
            continue
        for c in o.open_conflicts:
            c.status, c.resolution_note = "resolved", "Replaced by a newer AI check of the funder's page"
        ev = r.payload["evidence"][0]
        db.session.add(VerificationRecord(
            opportunity=o, agent_id=batch.agent_id, method="ai_check", outcome="confirmed", accepted=True,
            fields_checked=FIELDS, evidence_url=ev.get("url"), evidence_excerpt=ev.get("quote"),
            notes="Checked by AI against the funder's page. No person has confirmed it."))
        o.verification_status, o.needs_reverification = "verified", False
        o.last_checked_at, o.publication_status = utcnow(), "published"
        audit("opportunity.ai_published", o, {"batch": batch.id}, actor="agent:verification")
        published.append(o)
    db.session.flush()
    return published, held


def maybe_process(batch):
    if batch.status == "failed" or not enabled() or not batch.agent or batch.agent.key != "verification":
        return None
    db.session.flush()
    return process(batch)
