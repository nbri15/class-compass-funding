import json
from datetime import date, timedelta

from flask import Blueprint, Response, flash, redirect, render_template, request, url_for

from ..extensions import db
from ..models import (AuditLog, FundingOpportunity, ImportedRecord, Plan, ProviderUsage, ResearchLog, ResearchTask,
                      School, Setting, Trust, User, utcnow)
from ..research.coverage import gaps
from ..research.providers import month_spend
from ..research.runner import failed_alerts
from ..security import admin_required, audit

bp = Blueprint("admin", __name__, url_prefix="/admin")


@bp.route("/")
@admin_required
def dashboard():
    today = date.today()
    O = FundingOpportunity
    live = O.query.filter(O.publication_status != "archived", O.verification_status != "rejected")
    active = live.filter(O.status.in_(["open", "rolling"]),
                         (O.closing_date.is_(None)) | (O.closing_date >= today)).count()
    upcoming = live.filter((O.status == "upcoming") | (O.opening_date > today)).count()
    expired = live.filter((O.closing_date < today) | (O.status == "closed")).count()
    awaiting = live.filter((O.verification_status != "verified") | (O.needs_reverification.is_(True))).count()
    staged = ImportedRecord.query.filter_by(status="pending").count()
    recent = O.query.order_by(O.created_at.desc()).limit(8).all()
    deadlines = (live.filter(O.closing_date >= today, O.closing_date <= today + timedelta(days=60))
                 .order_by(O.closing_date).limit(10).all())
    agent_activity = ResearchLog.query.order_by(ResearchLog.created_at.desc()).limit(8).all()
    tasks_open = ResearchTask.query.filter(ResearchTask.status.in_(["queued", "running", "awaiting_import"])).count()
    schools_with_accounts = db.session.query(db.func.count(db.distinct(User.school_id))).filter(
        User.school_id.isnot(None)).scalar()
    coverage_gaps = gaps()[:8]
    return render_template(
        "admin/dashboard.html", total=live.count(), active=active, upcoming=upcoming, expired=expired,
        awaiting=awaiting, staged=staged, recent=recent, deadlines=deadlines, agent_activity=agent_activity,
        tasks_open=tasks_open, failed=failed_alerts(), coverage_gaps=coverage_gaps,
        schools_total=School.query.count(), schools_with_accounts=schools_with_accounts,
        spend=month_spend(), usage_count=ProviderUsage.query.count())


@bp.route("/users", methods=["GET", "POST"])
@admin_required
def users():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        role = request.form.get("role", "school")
        if role not in ("admin", "school"):
            role = "school"
        if not email or User.query.filter_by(email=email).first():
            flash("Email missing or already in use.", "danger")
        else:
            u = User(email=email, name=request.form.get("name"), role=role,
                     school_id=request.form.get("school_id", type=int) if role == "school" else None,
                     trust_id=request.form.get("trust_id", type=int) if role == "school" else None)
            try:
                u.set_password(request.form.get("password", ""))
            except ValueError as e:
                flash(str(e), "danger")
                return redirect(url_for("admin.users"))
            if role == "school" and not (u.school_id or u.trust_id):
                flash("School accounts must be linked to a school or trust.", "danger")
                return redirect(url_for("admin.users"))
            db.session.add(u)
            audit("user.created", u, {"role": role})
            db.session.commit()
            flash("Account created. Share the password securely; ask them to change it.", "success")
        return redirect(url_for("admin.users"))
    return render_template("admin/users.html", users=User.query.order_by(User.role, User.email).all(),
                           schools=School.query.order_by(School.name).all(), trusts=Trust.query.all())


@bp.post("/users/<int:uid>/toggle")
@admin_required
def toggle_user(uid):
    u = db.session.get(User, uid)
    u.is_active_account = not u.is_active_account
    audit("user.toggled", u, {"active": u.is_active_account})
    db.session.commit()
    return redirect(url_for("admin.users"))


@bp.route("/settings", methods=["GET", "POST"])
@admin_required
def settings():
    if request.method == "POST":
        try:
            limit = float(request.form.get("global_limit") or 0)
        except ValueError:
            limit = 0
        Setting.set("global_monthly_spend_limit_gbp", max(0, limit))
        Setting.set("ai_auto_publish", "1" if request.form.get("ai_auto_publish") else "0")
        for p in Plan.query.all():
            v = request.form.get(f"price_{p.code}")
            p.annual_price_gbp = float(v) if v else None
        audit("settings.updated", None, {"global_limit": limit})
        db.session.commit()
        flash("Settings saved.", "success")
        return redirect(url_for("admin.settings"))
    return render_template("settings/index.html", global_limit=Setting.get("global_monthly_spend_limit_gbp", "0"),
                           plans=Plan.query.all(), spend=month_spend(),
                           ai_auto_publish=Setting.get("ai_auto_publish", "1") == "1")


@bp.route("/audit")
@admin_required
def audit_log():
    rows = AuditLog.query.order_by(AuditLog.created_at.desc()).limit(300).all()
    return render_template("admin/audit.html", rows=rows)


@bp.get("/backup.json")
@admin_required
def backup():
    from ..cli import _json_default, dump_all
    audit("backup.downloaded", None)
    db.session.commit()
    body = json.dumps(dump_all(), default=_json_default, indent=1)
    return Response(body, mimetype="application/json",
                    headers={"Content-Disposition": f"attachment; filename=ccf-backup-{date.today()}.json"})
