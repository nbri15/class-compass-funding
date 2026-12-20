import json
from datetime import date, datetime

from . import vocab


def money(v):
    if v is None:
        return "unknown"
    v = float(v)
    return f"£{v:,.0f}" if v.is_integer() else f"£{v:,.2f}"


def award_range(o):
    mn = o.get("min_award") if isinstance(o, dict) else o.min_award
    mx = o.get("max_award") if isinstance(o, dict) else o.max_award
    if mn is None and mx is None:
        return "Amount unknown"
    if mn is None:
        return f"Up to {money(mx)}"
    if mx is None:
        return f"From {money(mn)}"
    if float(mn) == float(mx):
        return money(mx)
    return f"{money(mn)}–{money(mx)}"


def fmt_date(d):
    if not d:
        return "—"
    if isinstance(d, str):
        try:
            d = date.fromisoformat(d[:10])
        except ValueError:
            return d
    return d.strftime("%d %b %Y")


def listval(v):
    if v is None:
        return "unknown"
    if v == []:
        return "none"
    return ", ".join(str(x).replace("_", " ") for x in v)


def humanise(v):
    if v is None:
        return "unknown"
    return str(v).replace("_", " ")


def register_helpers(app):
    app.jinja_env.filters.update(money=money, award_range=award_range, fmt_date=fmt_date, listval=listval,
                                 humanise=humanise,
                                 tojson_pretty=lambda v: json.dumps(v, indent=2, default=str, ensure_ascii=False))

    @app.context_processor
    def inject():
        return {"vocab": vocab, "today": date.today(), "now": datetime.now()}
