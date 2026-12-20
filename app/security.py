from functools import wraps

from flask import abort, g, request
from flask_login import current_user

from .extensions import db
from .models import AuditLog


def admin_required(view):
    @wraps(view)
    def wrapped(*a, **kw):
        if not current_user.is_authenticated:
            from flask import redirect, url_for
            return redirect(url_for("auth.login", next=request.path))
        if not current_user.is_admin:
            abort(403)
        return view(*a, **kw)
    return wrapped


def school_user_required(view):
    @wraps(view)
    def wrapped(*a, **kw):
        if not current_user.is_authenticated:
            from flask import redirect, url_for
            return redirect(url_for("auth.login", next=request.path))
        if current_user.is_admin:
            return view(*a, **kw)
        if current_user.school_id is None:
            abort(403)
        return view(*a, **kw)
    return wrapped


def can_access_school(school_id: int) -> bool:
    """Server-side scoping: school users see only their own school (or their MAT's schools)."""
    if not current_user.is_authenticated:
        return False
    if current_user.is_admin:
        return True
    if current_user.school_id == school_id:
        return True
    if current_user.trust_id:
        from .models import School
        s = db.session.get(School, school_id)
        return bool(s and s.trust_id == current_user.trust_id)
    return False


def audit(action, entity=None, details=None, actor=None):
    uid = None
    if actor is None:
        try:
            if current_user and current_user.is_authenticated:
                uid = current_user.id
                actor = f"user:{uid}"
        except Exception:  # outside request context
            pass
    entry = AuditLog(
        user_id=uid, actor=actor or "system", action=action,
        entity_type=entity.__class__.__name__ if entity is not None else None,
        entity_id=getattr(entity, "id", None) if entity is not None else None,
        details=details,
    )
    db.session.add(entry)
    return entry


def apply_security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; style-src 'self' https://cdn.jsdelivr.net 'unsafe-inline'; "
        "script-src 'self' https://cdn.jsdelivr.net; img-src 'self' data:; font-src 'self' https://cdn.jsdelivr.net; "
        "frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
    )
    return resp
