import logging
import os

from flask import Flask, render_template

from .config import get_config
from .extensions import csrf, db, login_manager, migrate


def create_app(config_object=None):
    app = Flask(__name__)
    app.config.from_object(config_object or get_config())

    if os.environ.get("APP_ENV") == "production":
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

    logging.basicConfig(level=logging.INFO)

    db.init_app(app)
    migrate.init_app(app, db, compare_type=True)
    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.session_protection = "strong"

    from . import models  # noqa: F401  (register models)

    @login_manager.user_loader
    def load_user(uid):
        return db.session.get(models.User, int(uid))

    from .views.auth import bp as auth_bp
    from .views.admin import bp as admin_bp
    from .views.opportunities import bp as opp_bp
    from .views.research import bp as research_bp
    from .views.verification import bp as verify_bp
    from .views.schools import bp as schools_bp
    from .views.portal import bp as portal_bp
    for bp in (auth_bp, admin_bp, opp_bp, research_bp, verify_bp, schools_bp, portal_bp):
        app.register_blueprint(bp)

    from .security import apply_security_headers
    app.after_request(apply_security_headers)

    from .template_helpers import register_helpers
    register_helpers(app)

    from .cli import register_cli
    register_cli(app)

    @app.errorhandler(403)
    def forbidden(e):
        return render_template("error.html", code=403, message="You do not have access to this page."), 403

    @app.errorhandler(404)
    def not_found(e):
        return render_template("error.html", code=404, message="Page not found."), 404

    @app.errorhandler(413)
    def too_large(e):
        return render_template("error.html", code=413, message="That file is too large (15 MB limit)."), 413

    @app.get("/healthz")
    def healthz():
        return {"ok": True}

    with app.app_context():
        _bootstrap_admin_from_env(app)

    return app


def _bootstrap_admin_from_env(app):
    """Create the first admin from ADMIN_EMAIL / ADMIN_INITIAL_PASSWORD if no users exist.

    Render's free tier has no shell, so this is the easiest first-login route.
    Remove ADMIN_INITIAL_PASSWORD from Render once you have logged in and changed it.
    """
    email = os.environ.get("ADMIN_EMAIL")
    pw = os.environ.get("ADMIN_INITIAL_PASSWORD")
    if not (email and pw) or app.config.get("TESTING"):
        return
    from sqlalchemy import inspect
    from .models import User
    try:
        if not inspect(db.engine).has_table("user"):
            return
        if User.query.count() == 0:
            u = User(email=email.lower().strip(), role="admin", name="Administrator")
            u.set_password(pw)
            db.session.add(u)
            db.session.commit()
            app.logger.info("Bootstrapped first admin account.")
    except Exception as exc:  # never crash startup over this
        db.session.rollback()
        app.logger.warning("Admin bootstrap skipped: %s", exc.__class__.__name__)
