import json
from datetime import date, timedelta

from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask_login import current_user

from ..extensions import db
from ..models import FundingOpportunity, ResearchAgent, VerificationRecord, utcnow
from ..security import admin_required, audit
from .helpers import f_str

bp = Blueprint("verify", __name__, url_prefix="/admin/verification")

CORE_FIELDS = ["status_and_dates", "award_amounts", "eligibility", "applicant_types", "geography", "writing_policy"]
REQUIRED_FOR_VERIFIED = ["status_and_dates", "award_amounts", "eligibility", "writing_policy"]


@bp.route("/")
@admin_required
def queue():
    stale = utcnow() - timedelta(days=current_app.config["VERIFICATION_STALE_DAYS"])
    O = FundingOpportunity
    rows = (O.query.filter(O.publication_status != "archived", O.verification_status != "rejected")
            .filter((O.verification_status != "verified") | (O.needs_reverification.is_(True))
                    | (O.last_checked_at.is_(None)) | (O.last_checked_at < stale))
            .order_by(O.closing_date.is_(None), O.closing_date).all())
    proposals = (VerificationRecord.query.filter_by(accepted=False, outcome="proposed")
                 .order_by(VerificationRecord.created_at.desc()).all())
    agent = ResearchAgent.query.filter_by(key="verification").first()
    return render_template("verification/queue.html", rows=rows, proposals=proposals, agent=agent, stale=stale)


def _quick_queue():
    """Grants worth checking now: open or upcoming, nearest deadline first. Closed ones are left out."""
    stale = utcnow() - timedelta(days=current_app.config["VERIFICATION_STALE_DAYS"])
    O = FundingOpportunity
    rows = O.query.filter(O.publication_status != "archived", O.verification_status != "rejected",
                          O.status.notin_(["closed", "discontinued"]),
                          (O.closing_date.is_(None)) | (O.closing_date >= date.today()),
                          (O.verification_status != "verified") | (O.needs_reverification.is_(True))
                          | (O.last_checked_at.is_(None)) | (O.last_checked_at < stale)).all()
    order = {"open": 0, "rolling": 1, "upcoming": 2}
    rows.sort(key=lambda o: (o.closing_date or date.max, order.get(o.status, 3), o.name))
    return rows


@bp.route("/quick")
@admin_required
def quick():
    skip = [int(x) for x in request.args.get("skip", "").split(",") if x.isdigit()]
    rows = _quick_queue()
    todo = [o for o in rows if o.id not in skip]
    o = todo[0] if todo else None
    # The link is on the page itself, so a different address is not worth a warning; show repeats once.
    conflicts = list(dict.fromkeys((c.field_name, _shown(c.current_value), _shown(c.other_value))
                                   for c in (o.open_conflicts if o else []) if c.field_name != "source_url"))
    return render_template("verification/quick.html", o=o, left=len(todo), skipped=len(rows) - len(todo),
                           skip=skip, conflicts=conflicts)


def _shown(v):
    try:
        v = json.loads(v)
    except (TypeError, ValueError):
        return v
    return ", ".join(str(x).replace("_", " ") for x in v) if isinstance(v, list) else str(v).replace("_", " ")


@bp.post("/quick/<int:oid>")
@admin_required
def quick_save(oid):
    from .opportunities import publish_blockers
    o = db.session.get(FundingOpportunity, oid) or abort(404)
    skip = ",".join(x for x in request.form.get("skip", "").split(",") if x.isdigit())
    action = request.form.get("action")
    if action not in ("publish", "closed"):
        abort(400)
    if action == "publish" and not (o.source_url and o.geo_rules):
        flash("Add the funder's official page and the area covered before publishing.", "danger")
        return redirect(url_for("opps.detail", oid=oid))
    if action == "publish" and request.form.get("checked") != "yes":
        flash("Open the funder's page and tick the box to say you have checked it.", "danger")
        return redirect(url_for("verify.quick", skip=skip))
    phases = {"any": [], "primary": ["primary"]}.get(request.form.get("phases"))
    if o.eligible_phases is None and phases is not None:
        o.eligible_phases = phases
    for c in o.open_conflicts:
        c.status, c.resolution_note = "resolved", "Kept the current value after checking the funder's page"
    outcome = "confirmed" if action == "publish" else "expired"
    db.session.add(VerificationRecord(
        opportunity=o, user_id=current_user.id, method="manual_check", outcome=outcome, accepted=True,
        fields_checked=CORE_FIELDS if action == "publish" else ["status_and_dates"], evidence_url=o.source_url,
        notes="Quick verify"))
    o.last_checked_at, o.verification_status, o.needs_reverification = utcnow(), "verified", False
    if action == "closed":
        o.status, o.publication_status = "closed", "draft"
        flash(f"{o.name} marked closed.", "info")
    else:
        problems = publish_blockers(o)
        if problems:
            db.session.rollback()
            flash("Cannot publish: " + "; ".join(problems), "danger")
            return redirect(url_for("opps.detail", oid=oid))
        o.publication_status = "published"
        flash(f"{o.name} verified and published.", "success")
    audit("opportunity.quick_verified", o, {"outcome": outcome, "published": o.publication_status == "published"})
    db.session.commit()
    return redirect(url_for("verify.quick", skip=skip))


@bp.route("/<int:oid>", methods=["GET", "POST"])
@admin_required
def verify(oid):
    o = db.session.get(FundingOpportunity, oid) or abort(404)
    if request.method == "POST":
        outcome = request.form.get("outcome")
        checked = request.form.getlist("fields_checked")
        url = f_str("evidence_url")
        if outcome not in ("confirmed", "discrepancy", "expired", "not_found"):
            abort(400)
        if outcome == "confirmed":
            missing = [f for f in REQUIRED_FOR_VERIFIED if f not in checked]
            if missing or not url:
                flash("To mark verified you must check " + ", ".join(REQUIRED_FOR_VERIFIED).replace("_", " ")
                      + " on the official page and give its URL.", "danger")
                return redirect(url_for("verify.verify", oid=oid))
            if o.open_conflicts:
                flash("Resolve the open conflicts on this record first.", "danger")
                return redirect(url_for("opps.detail", oid=oid))
        rec = VerificationRecord(opportunity=o, user_id=current_user.id, method="manual_check", outcome=outcome,
                                 accepted=True, fields_checked=checked, notes=f_str("notes"), evidence_url=url,
                                 evidence_excerpt=f_str("evidence_excerpt"))
        db.session.add(rec)
        pid = request.form.get("proposal_id", type=int)
        if pid:
            prop = db.session.get(VerificationRecord, pid)
            if prop and prop.opportunity_id == o.id:
                prop.accepted = True
        o.last_checked_at = utcnow()
        if outcome == "confirmed":
            o.verification_status, o.needs_reverification = "verified", False
        elif outcome == "expired":
            o.status, o.verification_status, o.needs_reverification = "closed", "verified", False
        elif outcome == "discrepancy":
            o.verification_status, o.needs_reverification = "disputed", True
            if o.publication_status == "published":
                o.publication_status = "draft"
        elif outcome == "not_found":
            o.verification_status = "disputed"
            if o.publication_status == "published":
                o.publication_status = "draft"
        audit("opportunity.verified", o, {"outcome": outcome, "fields": checked})
        db.session.commit()
        flash(f"Verification recorded ({outcome}).", "success")
        return redirect(url_for("opps.detail", oid=oid))
    return render_template("verification/verify.html", o=o, core_fields=CORE_FIELDS, required=REQUIRED_FOR_VERIFIED)


@bp.post("/proposals/<int:vid>/<action>")
@admin_required
def proposal(vid, action):
    v = db.session.get(VerificationRecord, vid) or abort(404)
    if action == "dismiss":
        v.outcome, v.accepted = "dismissed", True
        flash("Proposal dismissed.", "info")
    elif action == "use":
        # Agent findings never verify a record by themselves; open the manual form pre-filled.
        db.session.commit()
        return redirect(url_for("verify.verify", oid=v.opportunity_id, proposal=v.id))
    else:
        abort(400)
    audit(f"verification_proposal.{action}", v.opportunity)
    db.session.commit()
    return redirect(url_for("verify.queue"))


def proposal_summary(v):
    try:
        return json.loads(v.notes or "{}")
    except json.JSONDecodeError:
        return {"notes": v.notes}
