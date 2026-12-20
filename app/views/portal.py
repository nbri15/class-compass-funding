"""School-facing portal (early version). Shows ONLY published + verified opportunities."""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from .. import vocab
from ..applications import default_checklist, drafting_permission, drafting_prompt
from ..extensions import db
from ..matching import evaluate
from ..models import (Application, FundingOpportunity, FundingOutcome, FundingReport, Plan, School, SchoolMatch,
                      utcnow)
from ..security import audit, can_access_school
from .helpers import f_date, f_num, f_str

bp = Blueprint("portal", __name__, url_prefix="/portal")

PERSONALISED_PLANS = {"standard", "pro", "mat"}
APP_SUPPORT_PLANS = {"pro", "mat"}


def _school_or_403(sid):
    s = db.session.get(School, sid) or abort(404)
    if not can_access_school(sid):
        abort(403)
    return s


def _public_opps():
    return FundingOpportunity.query.filter_by(publication_status="published", verification_status="verified").all()


@bp.route("/")
@login_required
def home():
    if current_user.is_admin:
        return render_template("portal/admin_pick.html", schools=School.query.order_by(School.name).all())
    if current_user.school_id:
        return redirect(url_for("portal.dashboard", sid=current_user.school_id))
    if current_user.trust_id:
        return render_template("portal/admin_pick.html",
                               schools=School.query.filter_by(trust_id=current_user.trust_id).all())
    abort(403)


@bp.route("/school/<int:sid>")
@login_required
def dashboard(sid):
    s = _school_or_403(sid)
    plan = s.effective_plan()
    today = date.today()
    opps = _public_opps()
    saved_ids = {m.opportunity_id for m in SchoolMatch.query.filter_by(school_id=sid, saved=True).all()}
    category = request.args.get("category")
    if category:
        opps = [o for o in opps if any(c.slug == category for c in o.categories)]
    items = []
    for o in opps:
        r = evaluate(s, o, today).as_dict() if plan in PERSONALISED_PLANS else None
        items.append({"o": o, "r": r, "saved": o.id in saved_ids})
    order = vocab.MATCH_CLASSES
    if plan in PERSONALISED_PLANS:
        items.sort(key=lambda i: (order.index(i["r"]["classification"]), i["o"].closing_date or date.max))
    recommended = [i for i in items if i["r"] and i["r"]["classification"] in ("strong", "potential")]
    upcoming = [i for i in items if i["r"] and i["r"]["classification"] == "upcoming"]
    deadlines = sorted([i for i in items if i["o"].closing_date and today <= i["o"].closing_date <= today + timedelta(days=45)
                        and (not i["r"] or i["r"]["classification"] != "ineligible")],
                       key=lambda i: i["o"].closing_date)
    new = [i for i in items if i["o"].created_at >= utcnow() - timedelta(days=14)]
    apps = Application.query.filter_by(school_id=sid).order_by(Application.updated_at.desc()).all()
    awarded = sum((a.outcome.amount_awarded or 0) for a in apps if a.outcome and a.outcome.amount_awarded)
    return render_template("portal/dashboard.html", s=s, plan=plan, items=items, recommended=recommended,
                           upcoming=upcoming, deadlines=deadlines, new=new, apps=apps, awarded=awarded,
                           saved=[i for i in items if i["saved"]], personalised=plan in PERSONALISED_PLANS,
                           category=category)


@bp.route("/school/<int:sid>/opportunity/<int:oid>")
@login_required
def opportunity(sid, oid):
    s = _school_or_403(sid)
    o = db.session.get(FundingOpportunity, oid) or abort(404)
    if not current_user.is_admin and not (o.publication_status == "published" and o.verification_status == "verified"):
        abort(404)
    plan = s.effective_plan()
    r = evaluate(s, o).as_dict() if plan in PERSONALISED_PLANS else None
    allowed, mode, reason = drafting_permission(o)
    return render_template("portal/opportunity.html", s=s, o=o, r=r, plan=plan, drafting_allowed=allowed,
                           drafting_reason=reason)


@bp.post("/school/<int:sid>/opportunity/<int:oid>/save")
@login_required
def toggle_save(sid, oid):
    _school_or_403(sid)
    m = SchoolMatch.query.filter_by(school_id=sid, opportunity_id=oid).first()
    if m is None:
        o = db.session.get(FundingOpportunity, oid) or abort(404)
        m = SchoolMatch(school_id=sid, opportunity_id=oid,
                        classification=evaluate(db.session.get(School, sid), o).classification())
        db.session.add(m)
    m.saved = not m.saved
    db.session.commit()
    return redirect(request.referrer or url_for("portal.dashboard", sid=sid))


# ------------------------------------------------------------ applications

@bp.post("/school/<int:sid>/applications/new")
@login_required
def application_new(sid):
    s = _school_or_403(sid)
    o = db.session.get(FundingOpportunity, request.form.get("opportunity_id", type=int)) or abort(400)
    a = Application(school=s, opportunity=o, status="idea", checklist=default_checklist(o), budget_lines=[],
                    outcomes=[])
    db.session.add(a)
    db.session.flush()
    audit("application.created", a)
    db.session.commit()
    return redirect(url_for("portal.application", aid=a.id))


@bp.route("/applications/<int:aid>", methods=["GET", "POST"])
@login_required
def application(aid):
    a = db.session.get(Application, aid) or abort(404)
    _school_or_403(a.school_id)
    plan = a.school.effective_plan()
    if request.method == "POST":
        try:
            a.project_title = f_str("project_title")
            a.project_summary = f_str("project_summary")
            a.need_evidence = f_str("need_evidence")
            a.lead_name = f_str("lead_name")
            a.notes = f_str("notes")
            st = request.form.get("status", a.status)
            a.status = st if st in vocab.APPLICATION_STATUSES else a.status
            a.submitted_on = f_date("submitted_on")
            a.amount_requested = f_num("amount_requested")
            a.budget_lines = _rows("budget_item", "budget_amount", "budget_quote", money=True)
            a.outcomes = [{"measure": m, "target": t} for m, t in
                          zip(request.form.getlist("outcome_measure"), request.form.getlist("outcome_target"))
                          if (m or "").strip()]
            done = set(request.form.getlist("check_done"))
            a.checklist = [{"item": c["item"], "done": str(i) in done} for i, c in enumerate(a.checklist or [])]
            extra = f_str("check_new")
            if extra:
                a.checklist = a.checklist + [{"item": extra, "done": False}]
            if a.status in ("successful", "unsuccessful"):
                out = a.outcome or FundingOutcome(application=a, result="awarded")
                out.result = "awarded" if a.status == "successful" else "declined"
                out.amount_awarded = f_num("amount_awarded")
                out.non_cash_award = f_str("non_cash_award")
                out.decision_date = f_date("decision_date")
                db.session.add(out)
            audit("application.updated", a, {"status": a.status})
            db.session.commit()
            flash("Saved.", "success")
        except ValueError as e:
            db.session.rollback()
            flash(str(e), "danger")
        return redirect(url_for("portal.application", aid=aid))
    allowed, mode, reason = drafting_permission(a.opportunity)
    prompt = drafting_prompt(a) if (allowed and plan in APP_SUPPORT_PLANS) else None
    budget_total = sum(Decimal(str(b.get("amount") or 0)) for b in (a.budget_lines or []))
    return render_template("applications/edit.html", a=a, plan=plan, drafting_allowed=allowed,
                           drafting_reason=reason, prompt=prompt, budget_total=budget_total,
                           support=plan in APP_SUPPORT_PLANS)


def _rows(item_key, amount_key, quote_key, money=False):
    out = []
    items, amounts = request.form.getlist(item_key), request.form.getlist(amount_key)
    quotes = set(request.form.getlist(quote_key))
    for i, (it, am) in enumerate(zip(items, amounts)):
        if not (it or "").strip():
            continue
        try:
            val = float(Decimal((am or "0").replace("£", "").replace(",", ""))) if money else am
        except InvalidOperation:
            raise ValueError(f"Budget amount '{am}' is not a number")
        out.append({"item": it.strip(), "amount": val, "quote_obtained": str(i) in quotes})
    return out


# ------------------------------------------------------------ reports & plans

@bp.route("/report/<int:rid>")
@login_required
def report(rid):
    rep = db.session.get(FundingReport, rid) or abort(404)
    _school_or_403(rep.school_id)
    if rep.includes_unverified and not current_user.is_admin:
        abort(404)
    return render_template("reports/report.html", rep=rep, d=rep.data)


@bp.post("/school/<int:sid>/report")
@login_required
def school_report(sid):
    s = _school_or_403(sid)
    if s.effective_plan() not in PERSONALISED_PLANS:
        flash("Personalised reports are part of the Standard plan.", "info")
        return redirect(url_for("portal.dashboard", sid=sid))
    from ..reports import build_report
    rep = build_report(s, include_unverified=False)
    db.session.commit()
    return redirect(url_for("portal.report", rid=rep.id))


@bp.route("/plans")
@login_required
def plans():
    return render_template("portal/plans.html", plans=Plan.query.all())
