from datetime import date

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from .. import vocab
from ..extensions import db
from ..models import (EligibilityCriterion, FieldConflict, Funder, FundingCategory, FundingOpportunity,
                      GeographicArea, OpportunityGeography, ResearchSource)
from ..research.importer import get_or_create_funder
from ..security import admin_required, audit
from .helpers import f_date, f_list_known, f_num, f_str

bp = Blueprint("opps", __name__, url_prefix="/admin/opportunities")


@bp.route("/")
@admin_required
def index():
    O = FundingOpportunity
    q = O.query.join(Funder)
    s = request.args.get("q", "").strip()
    if s:
        like = f"%{s}%"
        q = q.filter((O.name.ilike(like)) | (Funder.name.ilike(like)))
    for arg, col in (("status", O.status), ("verification", O.verification_status),
                     ("publication", O.publication_status)):
        if request.args.get(arg):
            q = q.filter(col == request.args[arg])
    if request.args.get("category"):
        q = q.filter(O.categories.any(FundingCategory.slug == request.args["category"]))
    if not request.args.get("publication"):
        q = q.filter(O.publication_status != "archived")
    rows = q.order_by(O.closing_date.is_(None), O.closing_date, O.name).all()
    return render_template("opportunities/index.html", rows=rows,
                           categories=FundingCategory.query.order_by(FundingCategory.name).all())


@bp.route("/<int:oid>")
@admin_required
def detail(oid):
    o = db.session.get(FundingOpportunity, oid) or abort(404)
    rounds = []
    if o.programme_key:
        rounds = FundingOpportunity.query.filter(FundingOpportunity.programme_key == o.programme_key,
                                                 FundingOpportunity.id != o.id).all()
    return render_template("opportunities/detail.html", o=o, rounds=rounds,
                           areas=GeographicArea.query.order_by(GeographicArea.name).all(),
                           sources=ResearchSource.query.filter_by(opportunity_id=o.id).all())


def _apply_form(o):
    o.name = f_str("name") or o.name
    o.funder = get_or_create_funder(f_str("funder_name") or "Unknown funder", f_str("funder_type"))
    o.description = f_str("description")
    o.round_label = f_str("round_label")
    o.min_award, o.max_award = f_num("min_award"), f_num("max_award")
    if o.min_award is not None and o.max_award is not None and o.min_award > o.max_award:
        raise ValueError("Minimum award is greater than maximum award")
    o.award_type = f_str("award_type") or "unknown"
    o.award_notes = f_str("award_notes")
    o.opening_date, o.closing_date = f_date("opening_date"), f_date("closing_date")
    o.is_rolling = {"yes": True, "no": False}.get(request.form.get("is_rolling"))
    o.date_notes = f_str("date_notes")
    o.status = f_str("status") or "unknown"
    o.geographic_scope = f_str("geographic_scope") or "unknown"
    o.geographic_notes = f_str("geographic_notes")
    o.eligible_phases = f_list_known("eligible_phases")
    o.eligible_school_types = f_list_known("eligible_school_types")
    o.eligible_applicant_types = f_list_known("eligible_applicant_types")
    o.fsm_min_percent, o.pp_min_percent = f_num("fsm_min_percent"), f_num("pp_min_percent")
    o.deprivation = f_str("deprivation") or "unknown"
    o.deprivation_notes = f_str("deprivation_notes")
    o.match_funding_required = f_str("match_funding_required") or "unknown"
    o.match_funding_notes = f_str("match_funding_notes")
    o.eligible_expenditure, o.excluded_expenditure = f_str("eligible_expenditure"), f_str("excluded_expenditure")
    o.ai_drafting_policy = f_str("ai_drafting_policy") or "unknown"
    o.third_party_writing_policy = f_str("third_party_writing_policy") or "unknown"
    o.writing_policy_notes = f_str("writing_policy_notes")
    o.source_url, o.application_url = f_str("source_url"), f_str("application_url")
    for u in (o.source_url, o.application_url):
        if u and not u.startswith(("http://", "https://")):
            raise ValueError("URLs must start with http:// or https://")
    o.workload = f_str("workload")
    o.categories = FundingCategory.query.filter(FundingCategory.slug.in_(request.form.getlist("categories"))).all()
    if o.status == "open" and o.closing_date and o.closing_date < date.today():
        raise ValueError("Status is 'open' but the closing date has passed")


@bp.route("/new", methods=["GET", "POST"])
@bp.route("/<int:oid>/edit", methods=["GET", "POST"])
@admin_required
def edit(oid=None):
    o = db.session.get(FundingOpportunity, oid) if oid else None
    if oid and o is None:
        abort(404)
    if request.method == "POST":
        is_new = o is None
        if is_new:
            o = FundingOpportunity(name=f_str("name") or "Untitled", verification_status="unverified",
                                   publication_status="draft")
        try:
            before = _snapshot(o) if not is_new else None
            _apply_form(o)
            if is_new:
                db.session.add(o)
                from ..research.dedupe import norm
                o.programme_key = norm(f"{o.funder.name} {o.name}")[:255]
            else:
                changes = {k: [before[k], v] for k, v in _snapshot(o).items() if before.get(k) != v}
                if changes and o.verification_status == "verified":
                    o.needs_reverification = True
            db.session.flush()
            audit("opportunity.created" if is_new else "opportunity.updated", o,
                  None if is_new else {"changed": list(changes)})
            db.session.commit()
            flash("Saved. New and edited records stay unverified/draft until verified.", "success")
            return redirect(url_for("opps.detail", oid=o.id))
        except ValueError as e:
            db.session.rollback()
            flash(str(e), "danger")
            if oid:
                o = db.session.get(FundingOpportunity, oid)
    return render_template("opportunities/edit.html", o=o,
                           categories=FundingCategory.query.order_by(FundingCategory.name).all())


def _snapshot(o):
    return {c.name: str(getattr(o, c.name)) for c in FundingOpportunity.__table__.columns
            if c.name not in ("updated_at", "created_at")}


@bp.post("/<int:oid>/publication")
@admin_required
def set_publication(oid):
    o = db.session.get(FundingOpportunity, oid) or abort(404)
    target = request.form.get("target")
    if target == "published":
        problems = publish_blockers(o)
        if problems:
            flash("Cannot publish: " + "; ".join(problems), "danger")
            return redirect(url_for("opps.detail", oid=oid))
    if target not in vocab.PUBLICATION_STATUSES:
        abort(400)
    o.publication_status = target
    audit(f"opportunity.{target}", o)
    db.session.commit()
    flash(f"Marked {target}.", "success")
    return redirect(url_for("opps.detail", oid=oid))


def publish_blockers(o):
    out = []
    if o.verification_status != "verified":
        out.append("record is not verified")
    if o.needs_reverification:
        out.append("record is flagged for re-verification")
    if o.open_conflicts:
        out.append("unresolved conflicting information")
    if not o.source_url:
        out.append("no official source URL")
    if not o.geo_rules:
        out.append("geographic eligibility not set")
    return out


@bp.post("/<int:oid>/geo")
@admin_required
def add_geo(oid):
    o = db.session.get(FundingOpportunity, oid) or abort(404)
    area = db.session.get(GeographicArea, request.form.get("area_id", type=int)) or abort(400)
    rule = request.form.get("rule", "include")
    if rule not in ("include", "exclude", "priority"):
        abort(400)
    o.geo_rules.append(OpportunityGeography(area=area, rule=rule))
    audit("opportunity.geo_added", o, {"area": area.name, "rule": rule})
    db.session.commit()
    return redirect(url_for("opps.detail", oid=oid))


@bp.post("/<int:oid>/geo/<int:gid>/delete")
@admin_required
def del_geo(oid, gid):
    g = db.session.get(OpportunityGeography, gid)
    if g and g.opportunity_id == oid:
        audit("opportunity.geo_removed", g.opportunity, {"area": g.area.name, "rule": g.rule})
        db.session.delete(g)
        db.session.commit()
    return redirect(url_for("opps.detail", oid=oid))


@bp.post("/<int:oid>/criteria")
@admin_required
def add_criterion(oid):
    o = db.session.get(FundingOpportunity, oid) or abort(404)
    text = f_str("description")
    if text:
        o.criteria.append(EligibilityCriterion(description=text,
                                               requires_confirmation=bool(request.form.get("requires_confirmation"))))
        audit("opportunity.criterion_added", o, {"text": text})
        db.session.commit()
    return redirect(url_for("opps.detail", oid=oid))


@bp.post("/<int:oid>/criteria/<int:cid>/delete")
@admin_required
def del_criterion(oid, cid):
    c = db.session.get(EligibilityCriterion, cid)
    if c and c.opportunity_id == oid:
        audit("opportunity.criterion_removed", c.opportunity, {"text": c.description})
        db.session.delete(c)
        db.session.commit()
    return redirect(url_for("opps.detail", oid=oid))


@bp.post("/conflicts/<int:cid>/resolve")
@admin_required
def resolve_conflict(cid):
    c = db.session.get(FieldConflict, cid) or abort(404)
    c.status = "resolved"
    c.resolution_note = f_str("note") or "Resolved"
    audit("conflict.resolved", c.opportunity, {"field": c.field_name, "note": c.resolution_note})
    db.session.commit()
    flash("Conflict marked resolved. Edit the record if a value needs changing.", "success")
    return redirect(url_for("opps.detail", oid=c.opportunity_id))


@bp.post("/<int:oid>/new-round")
@admin_required
def new_round(oid):
    """Start a new funding round: copies the record as draft/unverified, links history."""
    o = db.session.get(FundingOpportunity, oid) or abort(404)
    skip = {"id", "created_at", "updated_at", "verification_status", "publication_status", "last_checked_at",
            "opening_date", "closing_date", "round_label", "superseded_by_id", "needs_reverification"}
    n = FundingOpportunity(**{c.name: getattr(o, c.name) for c in FundingOpportunity.__table__.columns
                              if c.name not in skip})
    n.verification_status, n.publication_status, n.status = "unverified", "draft", "upcoming"
    n.round_label = f_str("round_label") or "New round"
    n.categories = list(o.categories)
    for g in o.geo_rules:
        n.geo_rules.append(OpportunityGeography(area=g.area, rule=g.rule))
    for c in o.criteria:
        n.criteria.append(EligibilityCriterion(description=c.description,
                                               requires_confirmation=c.requires_confirmation))
    db.session.add(n)
    db.session.flush()
    o.superseded_by_id = n.id
    if o.publication_status == "published":
        o.publication_status = "archived"
    audit("opportunity.new_round", n, {"previous": o.id})
    db.session.commit()
    flash("New round created as an unverified draft. Previous round kept as history.", "success")
    return redirect(url_for("opps.edit", oid=n.id))
