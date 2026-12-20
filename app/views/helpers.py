from datetime import date
from decimal import Decimal, InvalidOperation

from flask import request


def f_str(name):
    v = (request.form.get(name) or "").strip()
    return v or None


def f_num(name):
    v = f_str(name)
    if v is None:
        return None
    try:
        return Decimal(v.replace("£", "").replace(",", ""))
    except InvalidOperation:
        raise ValueError(f"{name}: '{v}' is not a number")


def f_int(name):
    v = f_num(name)
    return int(v) if v is not None else None


def f_date(name):
    v = f_str(name)
    if v is None:
        return None
    try:
        return date.fromisoformat(v)
    except ValueError:
        raise ValueError(f"{name}: '{v}' is not a date")


def f_tri_bool(name):
    return {"yes": True, "no": False}.get(request.form.get(name))


def f_list_known(name):
    """Tri-state list: '<name>__known' == 'unknown' -> None; otherwise the checked values (may be [])."""
    if request.form.get(f"{name}__known", "unknown") == "unknown":
        return None
    return request.form.getlist(name)
