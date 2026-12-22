import csv
import io
from datetime import date

import pytest
import requests

from app.extensions import db
from app.matching import profile_gaps, summarise
from app.models import School
from app.schools_import import GIAS_COLS, GiasUnavailable, fetch_gias, import_gias_csv
from tests.factories import make_opp

BASE = {"status": "Open", "la": "Lancashire", "phase": "Primary", "type": "Community school", "pupils": "200",
        "fsm_pct": "20.5", "religion": "Does not apply", "postcode": "bb7 1aa", "district": "Ribble Valley"}


def sheet(*rows, drop=None):
    cols = [c for c in GIAS_COLS.values() if c != drop]
    buf = io.StringIO()
    w = csv.DictWriter(buf, ["Extra"] + cols, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({GIAS_COLS[k]: v for k, v in {**BASE, **r}.items()})
    return buf.getvalue()


def school(urn):
    return School.query.filter_by(urn=urn).first()


ROWS = [{"urn": "100001", "name": "Alpha Primary"},
        {"urn": "100002", "name": "Beta High", "phase": "Secondary"},
        {"urn": "100003", "name": "Gone Primary", "status": "Closed"},
        {"urn": "100004", "name": "Leeds Primary", "la": "Leeds", "district": "Leeds"},
        {"urn": "119397", "name": "Barrow URC Primary School", "pupils": "199", "fsm_pct": "",
         "type": "Voluntary controlled school"}]


def test_loads_only_open_primaries_in_the_area_and_places_them(app):
    c, u, _, errs = import_gias_csv(sheet(*ROWS), la_filter="Lancashire", primary_only=True)
    db.session.commit()
    assert (c, u, errs) == (1, 1, [])
    a = school("100001")
    assert a.area.name == "Ribble Valley" and float(a.fsm_percent) == 20.5 and a.postcode == "BB7 1AA"
    assert school("100002") is None and school("100003") is None and school("100004") is None


def test_update_keeps_known_and_school_supplied_details(app):
    b = school("119397")
    prov = dict(b.provenance)
    prov["pupils"] = {"basis": "school_supplied", "source": "Head", "recorded": "2026-12-20"}
    b.provenance, b.pupils = prov, 206
    db.session.commit()
    import_gias_csv(sheet(*ROWS), la_filter="Lancashire", primary_only=True)
    db.session.commit()
    assert b.pupils == 206                       # the school told us
    assert float(b.fsm_percent) == 5.8           # blank in the file does not wipe it
    assert b.basis("district") == "public_verified"
    assert b.pilot_access_until and b.notes


def test_changed_columns_import_nothing(app):
    before = School.query.count()
    c, u, _, errs = import_gias_csv(sheet(*ROWS, drop="PercentageFSM"))
    assert (c, u) == (0, 0) and "PercentageFSM" in errs[0] and School.query.count() == before


class Reply:
    def __init__(self, status, text=""):
        self.status_code, self.raw = status, io.BytesIO(text.encode("cp1252"))

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_fetch_falls_back_to_yesterday(app):
    urls = []

    def get(url, **kw):
        urls.append(url)
        return Reply(404) if "20261222" in url else Reply(200, sheet(*ROWS))
    c, u, _, _ = fetch_gias("Lancashire", today=date(2026, 12, 22), get=get)
    assert (c, u) == (1, 1) and urls[2].endswith("edubaseallstatefunded20261221.csv")
    assert "21 Dec 2026" in school("100001").provenance["name"]["source"]


def test_fetch_uses_the_full_file_if_the_small_one_is_missing(app):
    def get(url, **kw):
        return Reply(200, sheet(*ROWS)) if "edubasealldata" in url else Reply(404)
    assert fetch_gias(get=get)[:2] == (1, 1)


def test_fetch_problems_are_reported_not_hidden(app):
    def down(url, **kw):
        raise requests.ConnectionError()
    with pytest.raises(GiasUnavailable):
        fetch_gias(get=down)
    with pytest.raises(GiasUnavailable):
        fetch_gias(get=lambda url, **kw: Reply(404))
    with pytest.raises(GiasUnavailable):
        fetch_gias("Nowhere", get=lambda url, **kw: Reply(200, sheet(*ROWS)))


def test_list_shows_live_matches_and_gaps_without_running_anything(admin_client, app):
    import_gias_csv(sheet(*ROWS), la_filter="Lancashire", primary_only=True)
    make_opp("Live", areas=("Lancashire",), published=True)
    make_opp("Hidden", areas=("Lancashire",), verified=False)
    db.session.commit()
    a = school("100001")
    assert summarise([a])[a.id] == {"matches": 1, "upcoming": 0, "further": 0, "no": 0}
    assert profile_gaps(a) == ["Pupil Premium %", "PTA"]
    page = admin_client.get("/admin/schools/").get_data(as_text=True)
    assert "Alpha Primary" in page and "Pupil Premium %, PTA" in page and "all 1 live grants" in page
    using = admin_client.get("/admin/schools/?show=using").get_data(as_text=True)
    assert "Barrow URC" in using and "Alpha Primary" not in using
    detail = admin_client.get(f"/admin/schools/{a.id}").get_data(as_text=True)
    assert "Live" in detail and "not live" in detail


def test_hundreds_of_schools_page_quickly(admin_client, app):
    from sqlalchemy import event
    import_gias_csv(sheet(*[{"urn": str(200000 + i), "name": f"School {i:03}"} for i in range(480)]),
                    la_filter="Lancashire", primary_only=True)
    for i in range(12):
        make_opp(f"G{i}", areas=("Lancashire",), published=True)
    db.session.commit()
    seen = []
    event.listen(db.engine, "before_cursor_execute", lambda *x: seen.append(1))
    page = admin_client.get("/admin/schools/?page=2").get_data(as_text=True)
    assert "page 2 of 10" in page and len(seen) < 25, len(seen)


def test_upload_and_load_need_an_admin(school_client, app):
    assert school_client.post("/admin/schools/import-gias").status_code == 403


def test_fetch_reads_a_real_web_response(app, monkeypatch):
    import http.server
    import threading
    from app import schools_import
    body = sheet(*ROWS).encode("cp1252")

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *a):
            pass
    server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setattr(schools_import, "GIAS_BASE", f"http://127.0.0.1:{server.server_port}/")
    try:
        assert fetch_gias()[:2] == (1, 1)
    finally:
        server.shutdown()
        server.server_close()
