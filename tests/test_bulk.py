from datetime import date, timedelta
from pathlib import Path

from app.extensions import db
from app.models import FundingOpportunity, ImportBatch, ImportedRecord, School
from app.research import importer
from tests.factories import make_opp

SEED = Path(__file__).resolve().parent.parent / "seed_data"


def _import(name):
    doc, errs = importer.parse_json_input((SEED / name).read_text(encoding="utf-8"))
    b = importer.stage_document(doc, name, "json", pre_errors=errs)
    db.session.commit()
    return b


def _both():
    return _import("report_a_funding_report.json"), _import("report_b_funding_audit.json")


def test_bulk_approve_all_merges_the_eight_shared_grants_once(admin_client, app):
    a, b = _both()
    r = admin_client.post(f"/admin/research/imports/{a.id}/bulk",
                          data={"action": "approve", "record": [x.id for x in a.records]})
    assert r.status_code == 302 and r.headers["Location"].endswith("/admin/verification/quick")
    assert FundingOpportunity.query.count() == 24
    assert ImportedRecord.query.filter_by(batch_id=b.id, status="merged").count() == 8
    admin_client.post(f"/admin/research/imports/{b.id}/bulk",
                      data={"action": "approve", "record": [x.id for x in b.records]})
    assert FundingOpportunity.query.count() == 42
    assert ImportedRecord.query.filter_by(status="pending").count() == 0
    assert {o.publication_status for o in FundingOpportunity.query} == {"draft"}
    assert {o.verification_status for o in FundingOpportunity.query} == {"unverified"}
    assert {x.status for x in ImportBatch.query} == {"completed"}


def test_bulk_skips_errors_and_unticked(admin_client, app):
    a, _ = _both()
    bad, good, other = a.records[0], a.records[1], a.records[2]
    bad.validation_errors = [{"field": "x", "message": "bad"}]
    db.session.commit()
    admin_client.post(f"/admin/research/imports/{a.id}/bulk", data={"action": "approve", "record": [bad.id, good.id]})
    assert (bad.status, good.status, other.status) == ("pending", "approved", "pending")


def test_bulk_reject(admin_client, app):
    a, _ = _both()
    admin_client.post(f"/admin/research/imports/{a.id}/bulk", data={"action": "reject", "record": [a.records[0].id]})
    assert a.records[0].status == "rejected" and FundingOpportunity.query.count() == 0


def test_quick_verify_needs_the_tick_then_publishes(admin_client, app):
    o = make_opp("Quick", areas=("Lancashire",), verified=False, phases=None)
    db.session.commit()
    admin_client.post(f"/admin/verification/quick/{o.id}", data={"action": "publish"})
    assert o.publication_status == "draft"
    admin_client.post(f"/admin/verification/quick/{o.id}", data={"action": "publish", "checked": "yes",
                                                                 "phases": "any"})
    assert (o.publication_status, o.verification_status, o.eligible_phases) == ("published", "verified", [])
    assert len(o.verifications) == 1
    sid = School.query.filter_by(urn="119397").first().id
    assert "Quick" in admin_client.get(f"/portal/school/{sid}").get_data(as_text=True)


def test_quick_verify_leaves_phases_unknown_unless_told(admin_client, app):
    o = make_opp("Quick", verified=False, phases=None)
    db.session.commit()
    admin_client.post(f"/admin/verification/quick/{o.id}", data={"action": "publish", "checked": "yes", "phases": ""})
    assert o.eligible_phases is None and o.publication_status == "published"


def test_quick_verify_refuses_without_area(admin_client, app):
    o = make_opp("No area", areas=(), verified=False)
    db.session.commit()
    admin_client.post(f"/admin/verification/quick/{o.id}", data={"action": "publish", "checked": "yes"})
    assert (o.publication_status, o.verification_status) == ("draft", "unverified")


def test_quick_verify_order_skip_and_closed(admin_client, app):
    late = make_opp("Later grant", verified=False, closing=date.today() + timedelta(days=40))
    soon = make_opp("Sooner grant", verified=False, closing=date.today() + timedelta(days=4))
    make_opp("Shut grant", verified=False, status="closed")
    db.session.commit()
    page = admin_client.get("/admin/verification/quick").get_data(as_text=True)
    assert "Sooner grant" in page and "2 to check" in page
    assert "Later grant" in admin_client.get(f"/admin/verification/quick?skip={soon.id}").get_data(as_text=True)
    admin_client.post(f"/admin/verification/quick/{late.id}", data={"action": "closed"})
    assert late.status == "closed" and late.publication_status == "draft"


def test_quick_verify_shows_and_resolves_conflicts(admin_client, app):
    a, b = _both()
    ford = next(r for r in b.records if "Ford" in r.payload["grant_name"])
    admin_client.post(f"/admin/research/imports/{b.id}/bulk", data={"action": "approve", "record": [ford.id]})
    o = FundingOpportunity.query.one()
    assert o.open_conflicts
    page = admin_client.get("/admin/verification/quick").get_data(as_text=True)
    assert "Your reports disagreed" in page and "3000" in page
    o.source_url = "https://www.ford.co.uk/experience-ford/news/ford-britain-trust"
    db.session.commit()
    admin_client.post(f"/admin/verification/quick/{o.id}", data={"action": "publish", "checked": "yes"})
    assert not o.open_conflicts and o.publication_status == "published" and float(o.max_award) == 4000


def test_school_users_cannot_use_quick_or_bulk(school_client, app):
    o = make_opp("Q", verified=False)
    db.session.commit()
    assert school_client.get("/admin/verification/quick").status_code == 403
    assert school_client.post(f"/admin/verification/quick/{o.id}", data={"action": "publish"}).status_code == 403
    assert school_client.post("/admin/research/imports/1/bulk").status_code == 403


def test_older_report_does_not_fill_gaps_in_a_newer_check(app):
    from app.research.schema import EXAMPLE_OPPORTUNITY
    import copy
    old, new = copy.deepcopy(EXAMPLE_OPPORTUNITY), copy.deepcopy(EXAMPLE_OPPORTUNITY)
    old["dates"]["closing"], old["dates"]["opening"] = "2026-12-01", "2026-02-23"
    new["dates"]["opening"] = None

    def stage(p, d):
        b = importer.stage_document({"schema_version": "1.0", "research_date": d, "opportunities": [p]}, d, "json")
        db.session.commit()
        return b
    stage(old, "2026-12-20")
    importer.bulk_approve(stage(new, "2026-12-21").records)
    o = FundingOpportunity.query.one()
    assert o.closing_date is None and o.opening_date is None
    assert ImportedRecord.query.filter_by(status="merged").count() == 1


def test_bulk_approve_keeps_database_trips_low(app):
    from sqlalchemy import event
    a, b = _both()
    recs, seen = list(a.records), []
    event.listen(db.engine, "before_cursor_execute", lambda *x: seen.append(1))
    importer.bulk_approve(recs)
    db.session.commit()
    assert len(seen) < 230, len(seen)
