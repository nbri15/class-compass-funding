from app.applications import drafting_permission, drafting_prompt
from app.extensions import db
from app.models import Application, School, VerificationRecord
from app.views.opportunities import publish_blockers
from tests.factories import make_opp


def test_cannot_publish_unverified(admin_client, app):
    o = make_opp("Unverified grant", verified=False)
    db.session.commit()
    admin_client.post(f"/admin/opportunities/{o.id}/publication", data={"target": "published"})
    db.session.refresh(o)
    assert o.publication_status == "draft"
    assert "record is not verified" in publish_blockers(o)


def test_verify_requires_core_fields_and_url(admin_client, app):
    o = make_opp("To verify", verified=False)
    db.session.commit()
    admin_client.post(f"/admin/verification/{o.id}", data={"outcome": "confirmed", "fields_checked": ["award_amounts"]})
    db.session.refresh(o)
    assert o.verification_status == "unverified"
    admin_client.post(f"/admin/verification/{o.id}", data={
        "outcome": "confirmed", "evidence_url": "https://example.org/grant",
        "fields_checked": ["status_and_dates", "award_amounts", "eligibility", "writing_policy"]})
    db.session.refresh(o)
    assert o.verification_status == "verified" and o.last_checked_at is not None
    assert VerificationRecord.query.filter_by(opportunity_id=o.id).count() == 1
    admin_client.post(f"/admin/opportunities/{o.id}/publication", data={"target": "published"})
    db.session.refresh(o)
    assert o.publication_status == "published"


def test_school_sees_only_published_verified(school_client, app):
    pub = make_opp("Published grant", areas=("Lancashire",), published=True)
    draft = make_opp("Draft grant", areas=("Lancashire",), verified=False)
    db.session.commit()
    sid = School.query.filter_by(urn="119397").first().id
    html = school_client.get(f"/portal/school/{sid}").get_data(as_text=True)
    assert "Published grant" in html and "Draft grant" not in html
    assert school_client.get(f"/portal/school/{sid}/opportunity/{draft.id}").status_code == 404


def test_drafting_gate(app):
    o = make_opp("Lottery-like")
    o.third_party_writing_policy = "prohibited"
    o.ai_drafting_policy = "permitted"
    assert drafting_permission(o)[0] is False
    o.third_party_writing_policy = "unknown"
    assert drafting_permission(o)[0] is False  # unknown is never permission
    o.third_party_writing_policy = "permitted"
    assert drafting_permission(o)[0] is True
    s = School.query.filter_by(urn="119397").first()
    a = Application(school=s, opportunity=o, budget_lines=[], outcomes=[])
    p = drafting_prompt(a)
    assert "[SCHOOL TO COMPLETE" in p and "Do not invent" in p
