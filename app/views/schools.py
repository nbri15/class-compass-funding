from datetime import date

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

from .. import vocab
from ..extensions import db
from ..matching import match_school
from ..models import FundingReport, Plan, School, SchoolMatch, Trust
from ..reports import build_report
from ..schools_import import PROFILE_FIELDS, import_gias_csv, resolve_school_area, set_field
from ..security import admin_required, audit
from .helpers import f_date, f_int, f_num, f_str, f_tri_bool

bp = Blueprint("schools", __name__, url_prefix="/admin/schools")


@bp.route("/")
@admin_required
def index():
    q = School.query
    s = request.args.get("q", "").strip()
    if s:
        q = q.filter((School.name.ilike(f"%{s}%")) | (School.urn == s))
    return render_template("schools/index.html", rows=q.order_by(School.name).limit(300).all(), q=s)


FIELD_READERS = {
    "name": f_str, "urn": f_str, "postcode": f_str, "local_authority": f_str, "district": f_str,
    "phase": f_str, "school_type": f_str, "pupils": f_int, "fsm_percent": f_num, "pp_percent": f_num, "religious_character": f_str,
    "has_pta": f_tri_bool, "pta_is_registered_charity": f_tri_bool, "funding_priorities": f_str,
    "previous_funding": f_str, "other_eligibility_info": f_str,
}


@bp.route("/new", methods=["GET", "POST"])
@bp.route("/<int:sid>/edit", methods=["GET", "POST"])
@admin_required
def edit(sid=None):
    s = db.session.get(School, sid) if sid else None
    if sid and s is None:
        abort(404)
    if request.method == "POST":
        is_new = s is None
        if is_new:
            s = School(name=f_str("name") or "Unnamed school", provenance={})
            db.session.add(s)
        try:
            for field in PROFILE_FIELDS:
                val = FIELD_READERS[field](field)
                basis = request.form.get(f"{field}__basis", "unverified")
                if basis not in vocab.PROVENANCE:
                    basis = "unverified"
                src = f_str(f"{field}__source") or (s.provenance or {}).get(field, {}).get("source") or "Admin entry"
                old = getattr(s, field)
                old_basis = s.basis(field)
                if is_new or old != val or old_basis != basis:
                    set_field(s, field, val, basis, src)
            if s.urn and not s.urn.isdigit():
                raise ValueError("URN must be digits only")
            s.pta_name, s.pta_charity_number = f_str("pta_name"), f_str("pta_charity_number")
            s.notes = f_str("notes")
            plan = f_str("plan_code") or "free"
            s.plan_code = plan if db.session.get(Plan, plan) else "free"
            s.pilot_access_until = f_date("pilot_access_until")
            s.trust_id = request.form.get("trust_id", type=int) or None
            resolve_school_area(s)
            db.session.flush()
            audit("school.created" if is_new else "school.updated", s)
            db.session.commit()
            flash("School saved.", "success")
            return redirect(url_for("schools.detail", sid=s.id))
        except ValueError as e:
            db.session.rollback()
            flash(str(e), "danger")
            s = db.session.get(School, sid) if sid else None
    return render_template("schools/edit.html", s=s, plans=Plan.query.all(), trusts=Trust.query.all(),
                           fields=PROFILE_FIELDS)


@bp.route("/<int:sid>")
@admin_required
def detail(sid):
    s = db.session.get(School, sid) or abort(404)
    matches = (SchoolMatch.query.filter_by(school_id=sid).all())
    order = vocab.MATCH_CLASSES
    matches.sort(key=lambda m: (order.index(m.classification), m.opportunity.closing_date or date.max))
    reports = FundingReport.query.filter_by(school_id=sid).order_by(FundingReport.generated_at.desc()).limit(10).all()
    return render_template("schools/detail.html", s=s, matches=matches, reports=reports)


@bp.post("/<int:sid>/match")
@admin_required
def run_match(sid):
    s = db.session.get(School, sid) or abort(404)
    res = match_school(s)
    audit("school.matched", s, {"opportunities": len(res)})
    db.session.commit()
    flash(f"Matched against {len(res)} opportunities (including unverified records — admin view only).", "success")
    return redirect(url_for("schools.detail", sid=sid))


@bp.post("/<int:sid>/report")
@admin_required
def make_report(sid):
    s = db.session.get(School, sid) or abort(404)
    rep = build_report(s, include_unverified=bool(request.form.get("include_unverified")),
                       report_type=request.form.get("report_type", "full"))
    audit("report.generated", s, {"report": rep.id, "unverified": rep.includes_unverified})
    db.session.commit()
    return redirect(url_for("portal.report", rid=rep.id))


@bp.route("/import-gias", methods=["GET", "POST"])
@admin_required
def gias():
    if request.method == "POST":
        up = request.files.get("file")
        if not up or not up.filename.lower().endswith(".csv"):
            flash("Upload the GIAS establishment CSV.", "danger")
            return redirect(url_for("schools.gias"))
        raw = up.read()
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = raw.decode("cp1252", errors="replace")
        c, u, sk, errs = import_gias_csv(text, la_filter=f_str("la"))
        audit("school.gias_import", None, {"created": c, "updated": u, "skipped": sk, "errors": len(errs)})
        db.session.commit()
        flash(f"GIAS import: {c} created, {u} updated, {sk} skipped, {len(errs)} errors.", "success")
        for e in errs[:10]:
            flash(e, "warning")
        return redirect(url_for("schools.index"))
    return render_template("schools/gias.html")
