import io
import json
from pathlib import Path

from app.models import FundingOpportunity, ImportBatch, ImportedRecord, ResearchAgent, School
from tests.factories import make_opp

SEED = Path(__file__).resolve().parent.parent / "seed_data"


def test_admin_pages_render(admin_client, app):
    from app.extensions import db
    o = make_opp("Render me", areas=("Lancashire",))
    db.session.commit()
    s = School.query.filter_by(urn="119397").first()
    a = ResearchAgent.query.first()
    for path in ["/admin/", "/admin/opportunities/", f"/admin/opportunities/{o.id}", f"/admin/opportunities/{o.id}/edit",
                 "/admin/opportunities/new", "/admin/research/agents", f"/admin/research/agents/{a.id}",
                 f"/admin/research/agents/{a.id}/prompt", "/admin/research/tasks", "/admin/research/imports",
                 "/admin/research/coverage", "/admin/research/sources", "/admin/research/logs",
                 "/admin/verification/", f"/admin/verification/{o.id}", "/admin/schools/", f"/admin/schools/{s.id}",
                 f"/admin/schools/{s.id}/edit", "/admin/schools/new", "/admin/schools/import-gias", "/admin/users",
                 "/admin/settings", "/admin/audit", "/admin/research/schema.json", "/admin/research/template.csv",
                 "/admin/backup.json", "/portal/", f"/portal/school/{s.id}", "/portal/plans"]:
        r = admin_client.get(path)
        assert r.status_code == 200, (path, r.status_code)


def test_full_import_review_flow_via_http(admin_client, app):
    text = (SEED / "report_a_funding_report.json").read_text(encoding="utf-8")
    r = admin_client.post("/admin/research/imports/new", data={"label": "A", "pasted": text}, follow_redirects=True)
    assert r.status_code == 200 and "staged for review" in r.get_data(as_text=True)
    b = ImportBatch.query.first()
    rec = ImportedRecord.query.filter_by(batch_id=b.id).first()
    assert admin_client.get(f"/admin/research/records/{rec.id}").status_code == 200
    admin_client.post(f"/admin/research/records/{rec.id}/approve")
    o = FundingOpportunity.query.first()
    assert o and o.publication_status == "draft"
    r = admin_client.post("/admin/research/imports/new", data={"label": "B", "pasted":
                          (SEED / "report_b_funding_audit.json").read_text(encoding="utf-8")}, follow_redirects=True)
    b2 = ImportBatch.query.order_by(ImportBatch.id.desc()).first()
    assert admin_client.get(f"/admin/research/imports/compare?batch={b.id}&batch={b2.id}").status_code == 200
    s = School.query.filter_by(urn="119397").first()
    assert "Funding matches" in admin_client.get(f"/admin/schools/{s.id}").get_data(as_text=True)
    r = admin_client.post(f"/admin/schools/{s.id}/report", data={"include_unverified": "1"}, follow_redirects=True)
    assert "ADMIN DRAFT" in r.get_data(as_text=True)


def test_pdf_upload_is_stored_for_review(admin_client, app):
    from pypdf import PdfWriter
    w = PdfWriter()
    w.add_blank_page(width=200, height=200)
    buf = io.BytesIO()
    w.write(buf)
    buf.seek(0)
    r = admin_client.post("/admin/research/imports/new", data={"label": "pdf", "file": (buf, "report.pdf")},
                          content_type="multipart/form-data", follow_redirects=True)
    assert r.status_code == 200 and "Conversion prompt" in r.get_data(as_text=True)
    assert ImportBatch.query.filter_by(input_type="pdf").count() == 1


def test_application_flow(school_client, app):
    from app.extensions import db
    o = make_opp("Apply to me", areas=("Lancashire",), published=True)
    o.third_party_writing_policy = "prohibited"
    db.session.commit()
    s = School.query.filter_by(urn="119397").first()
    r = school_client.post(f"/portal/school/{s.id}/applications/new", data={"opportunity_id": o.id})
    assert r.status_code == 302
    page = school_client.get(r.headers["Location"]).get_data(as_text=True)
    assert "must write it" in page and "Drafting helper prompt" not in page


def _import_both(c):
    for label, fn in (("A", "report_a_funding_report.json"), ("B", "report_b_funding_audit.json")):
        c.post("/admin/research/imports/new",
               data={"label": label, "pasted": (SEED / fn).read_text(encoding="utf-8")})


def _rec(batch_label, name):
    b = ImportBatch.query.filter_by(label=batch_label).first()
    return next(r for r in b.records if r.payload["grant_name"] == name)


def test_second_copy_can_be_merged_through_the_page_after_first_is_approved(admin_client, app):
    _import_both(admin_client)
    a, b = _rec("A", "Ford Britain Trust grants"), _rec("B", "Ford Britain Trust grants")
    # both directions are flagged, including the report that was imported first
    assert "likely match" in admin_client.get(f"/admin/research/records/{a.id}").get_data(as_text=True)
    admin_client.post(f"/admin/research/records/{a.id}/approve")
    page = admin_client.get(f"/admin/research/records/{b.id}").get_data(as_text=True)
    oid = FundingOpportunity.query.one().id
    assert f"Merge into #{oid}" in page
    admin_client.post(f"/admin/research/records/{b.id}/merge", data={"opportunity_id": oid})
    assert FundingOpportunity.query.count() == 1
    assert {"max_award", "status"} <= {c.field_name for c in FundingOpportunity.query.one().conflicts}


def test_every_record_page_renders_and_one_generic_word_is_not_a_duplicate(admin_client, app):
    _import_both(admin_client)
    for r in ImportedRecord.query.all():
        assert admin_client.get(f"/admin/research/records/{r.id}").status_code == 200
    r = _rec("A", "Free Trees for Schools and Communities")
    assert "LoveReading4Kids" not in admin_client.get(f"/admin/research/records/{r.id}").get_data(as_text=True)


def test_coverage_matrix_does_not_query_per_area(app):
    from sqlalchemy import event
    from app.extensions import db
    from app.research.coverage import build_matrix
    for i in range(6):
        make_opp(f"Grant {i}", areas=("Lancashire",))
    db.session.commit()
    seen = []
    event.listen(db.engine, "before_cursor_execute", lambda *a: seen.append(a[2]))
    build_matrix()
    assert len(seen) <= 14, len(seen)


def test_unknown_phases_are_shown_as_unknown_not_hidden(admin_client, app):
    import re
    _import_both(admin_client)
    r = _rec("A", "Alice's WonderDance Foundation")
    page = admin_client.get(f"/admin/research/records/{r.id}").get_data(as_text=True)
    assert re.search(r"School phases</dt><dd[^>]*>unknown", page)
