from datetime import timedelta
from urllib.parse import urlparse

from flask import Blueprint, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user

from ..extensions import db
from ..models import User, utcnow
from ..security import audit

bp = Blueprint("auth", __name__)

MAX_FAILS = 5
LOCK_MINUTES = 15


def _safe_next(target):
    if not target:
        return None
    p = urlparse(target)
    return target if not p.netloc and not p.scheme and target.startswith("/") else None


@bp.route("/")
def home():
    if not current_user.is_authenticated:
        return redirect(url_for("auth.login"))
    return redirect(url_for("admin.dashboard" if current_user.is_admin else "portal.home"))


@bp.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        pw = request.form.get("password") or ""
        u = User.query.filter_by(email=email).first()
        now = utcnow()
        if u and u.locked_until and u.locked_until > now:
            flash("Too many failed attempts. Try again later.", "danger")
            return render_template("auth/login.html"), 429
        if u and u.is_active and u.check_password(pw):
            u.failed_logins, u.locked_until, u.last_login_at = 0, None, now
            login_user(u)
            audit("auth.login", u)
            db.session.commit()
            return redirect(_safe_next(request.args.get("next")) or url_for("auth.home"))
        if u:
            u.failed_logins += 1
            if u.failed_logins >= MAX_FAILS:
                u.locked_until = now + timedelta(minutes=LOCK_MINUTES)
                u.failed_logins = 0
            db.session.commit()
        flash("Email or password not recognised.", "danger")
    return render_template("auth/login.html")


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    return redirect(url_for("auth.login"))


@bp.route("/account/password", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        if not current_user.check_password(request.form.get("current", "")):
            flash("Current password is incorrect.", "danger")
        elif request.form.get("new") != request.form.get("confirm"):
            flash("New passwords do not match.", "danger")
        else:
            try:
                current_user.set_password(request.form.get("new", ""))
                audit("auth.password_changed", current_user)
                db.session.commit()
                flash("Password changed.", "success")
                return redirect(url_for("auth.home"))
            except ValueError as e:
                flash(str(e), "danger")
    return render_template("auth/password.html")
