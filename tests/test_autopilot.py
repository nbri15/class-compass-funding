import copy
import json
from pathlib import Path

import pytest

from app.extensions import db
from app.models import FundingOpportunity, ImportBatch, School, Setting, User, VerificationRecord
from app.research import autopilot, importer
from app.research.schema import EXAMPLE_OPPORTUNITY

ROOT = Path(__file__).resolve().parent.parent


def good(**kw):
    p = copy.deepcopy(EXAMPLE_OPPORTUNITY)
    p["researcher_confidence"] = "high"
    p.update(kw)
    return p


def stage(*opps, agent="verification", day="2026-12-21"):
    b = importer.stage_document({"schema_version": "1.0", "agent": agent, "research_date": day,
                                 "opportunities": list(opps)}, day, "json")
    db.session.commit()
    return b


def test_confirmed_grant_is_published_and_recorded_as_ai(app):
    pub, held = autopilot.maybe_process(stage(good()))
    o = pub[0]
    assert not held and o.publication_status == "published" and o.checked_by == "AI"
    v = VerificationRecord.query.one()
    assert v.user_id is None and v.method == "ai_check"


@pytest.mark.parametrize("change", [
    {"researcher_confidence": "medium"}, {"status": "unknown"}, {"eligible_applicant_types": None},
    {"evidence": [{"url": "https://someblog.example/x", "quote": "open now", "accessed": "2026-12-20"}]},
    {"evidence": [{"url": "https://www.example.org/grants", "quote": None, "accessed": "2026-12-20"}]}])
def test_uncertain_grants_are_held(app, change):
    pub, held = autopilot.maybe_process(stage(good(**change)))
    assert not pub and len(held) == 1
    assert FundingOpportunity.query.one().publication_status == "draft"


def test_other_imports_and_switched_off_are_never_auto_published(app):
    assert autopilot.maybe_process(stage(good(), agent="national")) is None
    Setting.set("ai_auto_publish", "0")
    assert autopilot.maybe_process(stage(good())) is None
    assert FundingOpportunity.query.count() == 0


def test_newer_ai_check_updates_an_ai_record_but_not_a_human_one(app):
    autopilot.maybe_process(stage(good()))
    db.session.commit()
    o = FundingOpportunity.query.one()
    newer = good(award={"min": None, "max": 750, "currency": "GBP", "type": "cash", "notes": None})
    autopilot.maybe_process(stage(newer, day="2026-12-28"))
    db.session.commit()
    assert float(o.max_award) == 750 and o.publication_status == "published" and not o.open_conflicts
    o.verifications.append(VerificationRecord(user_id=User.query.first().id, method="manual_check",
                                              outcome="confirmed", accepted=True))
    db.session.commit()
    db.session.expire(o)
    newest = good(award={"min": None, "max": 99, "currency": "GBP", "type": "cash", "notes": None})
    pub, held = autopilot.maybe_process(stage(newest, day="2027-01-04"))
    assert float(o.max_award) == 750 and not pub and held


def test_checked_files_import_once_on_deploy(app):
    r = app.test_cli_runner().invoke(args=["seed-reports"])
    assert r.exit_code == 0, r.output
    assert "12 published, 4 held" in r.output
    n = ImportBatch.query.count()
    app.test_cli_runner().invoke(args=["seed-reports"])
    assert ImportBatch.query.count() == n
    from app.matching import evaluate
    s = School.query.filter_by(urn="119397").first()
    pub = FundingOpportunity.query.filter_by(publication_status="published").all()
    assert not [o.name for o in pub if evaluate(s, o).classification() == "ineligible"]
    json.loads((ROOT / "checked" / "checked-grants-21-dec.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("change", [{"status": "closed"}, {"researcher_confidence": "low"}])
def test_live_grant_is_taken_down_when_a_recheck_finds_it_closed_or_doubtful(app, change):
    autopilot.maybe_process(stage(good()))
    db.session.commit()
    o = FundingOpportunity.query.one()
    assert o.publication_status == "published"
    autopilot.maybe_process(stage(good(**change), day="2026-12-28"))
    db.session.commit()
    assert o.publication_status == "draft"
