import json
from datetime import timedelta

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
