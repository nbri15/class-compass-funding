"""Research coverage matrix and the deterministic coverage auditor (Agent 5's local half).

The matrix never claims completeness: every cell shows when it was last researched, and cells that
were never researched or have gone stale are flagged as gaps.
"""
from datetime import datetime, timedelta

from flask import current_app

from ..extensions import db
from ..models import (CoverageRecord, FundingCategory, FundingOpportunity, GeographicArea, OpportunityGeography,
                      ResearchAgent, ResearchTask, VerificationRecord, utcnow)
from ..security import audit


# Research starts locally and works outwards, so gaps are listed in this order.
FOCUS_ORDER = ["Lancashire", "Ribble Valley", "England", "North West", "United Kingdom"]


def _focus(area):
    return FOCUS_ORDER.index(area.name) if area.name in FOCUS_ORDER else len(FOCUS_ORDER)


def _child_map():
    """parent_id -> child ids, loaded in one query (the database may be a long network hop away)."""
    out = {}
    for aid, pid in db.session.query(GeographicArea.id, GeographicArea.parent_id):
        out.setdefault(pid, []).append(aid)
    return out


def _descendant_ids(area_id, children):
    ids, stack = set(), [area_id]
    while stack:
        a = stack.pop()
        ids.add(a)
        stack.extend(children.get(a, []))
    return ids


def build_matrix(now=None):
    now = now or utcnow()
    stale_days = current_app.config.get("COVERAGE_STALE_DAYS", 60)
    cats = FundingCategory.query.order_by(FundingCategory.name).all()
    areas = GeographicArea.query.filter_by(coverage_priority=True).order_by(GeographicArea.id).all()
    records = {(r.category_id, r.area_id): r for r in CoverageRecord.query.all()}

    opps = (FundingOpportunity.query.filter(FundingOpportunity.publication_status != "archived").all())
    opp_areas = {}
    for g in OpportunityGeography.query.filter_by(rule="include").all():
        opp_areas.setdefault(g.opportunity_id, set()).add(g.area_id)
    last_ver = dict(db.session.query(VerificationRecord.opportunity_id, db.func.max(VerificationRecord.created_at))
                    .filter(VerificationRecord.accepted.is_(True)).group_by(VerificationRecord.opportunity_id).all())

    children = _child_map()
    rows = []
    for a in areas:
        desc = _descendant_ids(a.id, children)
        cells = []
        for c in cats:
            in_cell = [o for o in opps if c in o.categories and opp_areas.get(o.id, set()) & desc]
            verified = [o for o in in_cell if o.verification_status == "verified"]
            rec = records.get((c.id, a.id))
            last_r = rec.last_researched_at if rec else None
            lv = max((last_ver[o.id] for o in in_cell if o.id in last_ver), default=None)
            if last_r is None:
                state = "never"
            elif last_r < now - timedelta(days=stale_days):
                state = "stale"
            else:
                state = "recent"
            cells.append({"category": c, "area": a, "total": len(in_cell), "verified": len(verified),
                          "last_researched": last_r, "last_verified": lv,
                          "sources": rec.sources_investigated if rec else 0, "state": state,
                          "notes": rec.notes if rec else None})
        rows.append({"area": a, "cells": cells})
    return cats, rows


def gaps(now=None):
    _, rows = build_matrix(now)
    out = [cell for r in rows for cell in r["cells"] if cell["state"] != "recent" or cell["verified"] == 0]
    order = {"never": 0, "stale": 1, "recent": 2}
    out.sort(key=lambda c: (order[c["state"]], c["verified"], _focus(c["area"]), c["area"].id))
    return out


def coverage_text_summary(limit=40):
    lines = []
    for g in gaps()[:limit]:
        lr = g["last_researched"].date().isoformat() if g["last_researched"] else "never"
        lines.append(f"- {g['category'].name} / {g['area'].name}: last researched {lr}; "
                     f"{g['verified']} verified of {g['total']} recorded")
    return "\n".join(lines) or "(no gaps recorded)"


def record_research(category_slugs, area_names, when=None, sources=0, note=None):
    """Mark matrix cells as researched (called when an import batch is staged)."""
    when = when or utcnow()
    cats = FundingCategory.query.filter(FundingCategory.slug.in_(category_slugs or [])).all()
    areas = []
    for n in area_names or []:
        a = GeographicArea.query.filter(db.func.lower(GeographicArea.name) == n.strip().lower()).first()
        if a:
            areas.append(a)
    for c in cats:
        for a in areas:
            rec = CoverageRecord.query.filter_by(category_id=c.id, area_id=a.id).first()
            if rec is None:
                rec = CoverageRecord(category_id=c.id, area_id=a.id, sources_investigated=0)
                db.session.add(rec)
            if rec.last_researched_at is None or when > rec.last_researched_at:
                rec.last_researched_at = when
            rec.sources_investigated = (rec.sources_investigated or 0) + (sources or 0)
            if note:
                rec.notes = note
    return len(cats) * len(areas)


def record_batch_coverage(batch):
    scope = batch.scope or {}
    cats = scope.get("categories") or sorted({s for r in batch.records for s in (r.payload.get("categories") or [])})
    areas = scope.get("areas") or []
    when = datetime.combine(batch.research_date, datetime.min.time()) if batch.research_date else utcnow()
    return record_research(cats, areas, when=when, sources=0, note=f"Batch {batch.id}: {batch.label}")


def run_coverage_audit(max_tasks=10, actor="agent:coverage"):
    """Deterministically create research tasks for the biggest gaps. No AI call needed."""
    agents = {a.key: a for a in ResearchAgent.query.all()}
    created = []
    for g in gaps():
        if len(created) >= max_tasks:
            break
        cat, area = g["category"], g["area"]
        if area.area_type in ("country", "nation"):
            spec = agents.get("specialist")
            agent = spec if spec and cat in spec.categories else agents.get("national")
        else:
            agent = agents.get("regional")
        if agent is None:
            continue
        key = f"coverage:{cat.slug}:{area.id}"
        exists = ResearchTask.query.filter(ResearchTask.dedupe_key == key,
                                           ResearchTask.status.in_(["queued", "running", "awaiting_import"])).first()
        if exists:
            continue
        why = "never researched" if g["state"] == "never" else (
            "research is stale" if g["state"] == "stale" else "no verified opportunities")
        t = ResearchTask(agent=agent, title=f"{cat.name} funding — {area.name}", category=cat, area=area,
                         instructions=f"Coverage gap ({why}). Find funding for {cat.name.lower()} available to "
                                      f"primary schools in {area.name}.",
                         priority=2 if g["state"] == "never" else 4, created_by=actor, dedupe_key=key)
        db.session.add(t)
        created.append(t)
    audit("coverage.audit", None, {"tasks_created": len(created)}, actor=actor)
    return created
