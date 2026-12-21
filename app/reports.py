"""Personalised funding reports (deterministic). Stored as JSON snapshots; rendered as printable HTML."""
from datetime import date, timedelta

from .extensions import db
from .matching import evaluate
from .models import FundingOpportunity, FundingReport, utcnow
from .vocab import MATCH_LABELS

ORDER = ["strong", "potential", "upcoming", "further_info", "ineligible"]


def _money(v):
    return None if v is None else float(v)


def build_report(school, include_unverified=False, report_type="full", today=None, persist=True):
    today = today or date.today()
    q = FundingOpportunity.query.filter(FundingOpportunity.publication_status != "archived",
                                        FundingOpportunity.verification_status != "rejected")
    if not include_unverified:
        q = q.filter(FundingOpportunity.publication_status == "published",
                     FundingOpportunity.verification_status == "verified")
    items = []
    for o in q.all():
        r = evaluate(school, o, today).as_dict()
        items.append({
            "opportunity_id": o.id, "name": o.name, "funder": o.funder.name,
            "classification": r["classification"], "label": MATCH_LABELS[r["classification"]],
            "min_award": _money(o.min_award), "max_award": _money(o.max_award), "award_type": o.award_type,
            "award_notes": o.award_notes,
            "opening_date": o.opening_date.isoformat() if o.opening_date else None,
            "closing_date": o.closing_date.isoformat() if o.closing_date else None,
            "date_notes": o.date_notes, "status": o.status,
            "reasons": r["reasons"], "missing": r["missing"], "blockers": r["blockers"],
            "workload": o.workload, "source_url": o.source_url, "application_url": o.application_url,
            "last_checked": o.last_checked_at.date().isoformat() if o.last_checked_at else None,
            "verified": o.verification_status == "verified", "checked_by": o.checked_by,
            "ai_drafting_policy": o.ai_drafting_policy, "third_party_writing_policy": o.third_party_writing_policy,
        })
    items.sort(key=lambda i: (ORDER.index(i["classification"]), i["closing_date"] or "9999"))
    if report_type == "weekly":
        cutoff = (today + timedelta(days=60)).isoformat()
        items = [i for i in items if i["classification"] != "ineligible"
                 and (i["closing_date"] is None or i["closing_date"] <= cutoff)]
    cash_ceiling = sum(i["max_award"] or 0 for i in items
                       if i["classification"] == "strong" and i["award_type"] == "cash")
    data = {
        "school": {"name": school.name, "urn": school.urn, "local_authority": school.local_authority,
                   "phase": school.phase, "fsm_percent": float(school.fsm_percent) if school.fsm_percent is not None else None},
        "generated": today.isoformat(), "includes_unverified": include_unverified,
        "items": items,
        "counts": {k: sum(1 for i in items if i["classification"] == k) for k in ORDER},
        "strong_cash_ceiling": cash_ceiling,
        "disclaimer": ("Amounts are funder maximums, not expected income. No likelihood of success is estimated. "
                       "Always confirm details on the funder's official page before applying."),
    }
    if persist:
        rep = FundingReport(school_id=school.id, report_type=report_type, includes_unverified=include_unverified,
                            data=data, generated_at=utcnow())
        db.session.add(rep)
        db.session.flush()
        return rep
    return data
