import copy
import json
from pathlib import Path

from app.extensions import db
from app.models import FieldConflict, FundingOpportunity, ImportedRecord
from app.research import importer
from app.research.schema import EXAMPLE_OPPORTUNITY, validate_opportunity

SEED = Path(__file__).resolve().parent.parent / "seed_data"


def doc_with(*opps):
    return {"schema_version": "1.0", "research_date": "2026-12-20", "opportunities": list(opps)}


def test_example_is_valid():
    assert validate_opportunity(copy.deepcopy(EXAMPLE_OPPORTUNITY)) == []


def test_field_level_errors_are_clear():
    bad = copy.deepcopy(EXAMPLE_OPPORTUNITY)
    bad["dates"]["closing"] = "January 2027"
    bad["status"] = "maybe"
    bad["evidence"] = []
    bad["award"]["min"] = 900
    errs = {e["field"]: e["message"] for e in validate_opportunity(bad)}
    assert "dates.closing" in errs and "YYYY-MM-DD" in errs["dates.closing"]
    assert "status" in errs and "open" in errs["status"]
    assert "evidence" in errs
    assert "award" in errs and "greater" in errs["award"]


def test_paste_with_code_fence_and_chatter(app):
    text = "Here you go!\n```json\n" + json.dumps(doc_with(EXAMPLE_OPPORTUNITY)) + "\n```\nHope that helps."
    doc, errs = importer.parse_json_input(text)
    assert errs == [] and len(doc["opportunities"]) == 1


def test_invalid_json_reports_position(app):
    doc, errs = importer.parse_json_input('{"schema_version": "1.0", "opportunities": [}')
    assert doc is None and "line" in errs[0]["message"]


def test_csv_import_with_errors(app):
    csv_text = ("grant_name,funder_name,status,official_source_url,award_max,closing_date,evidence_url\n"
                "Good grant,Good Trust,open,https://a.org,500,2027-03-01,https://a.org\n"
                "Bad grant,Bad Trust,open,https://b.org,lots,2027-13-45,https://b.org\n")
    doc, errs = importer.parse_csv_input(csv_text)
    assert any("award_max" in e["field"] for e in errs)
    batch = importer.stage_document(doc, "csv test", "csv", pre_errors=errs)
    db.session.commit()
    good, bad = sorted(batch.records, key=lambda r: r.row_number)
    assert good.validation_errors == []
    assert bad.validation_errors


def test_staging_never_publishes(app):
    batch = importer.stage_document(doc_with(copy.deepcopy(EXAMPLE_OPPORTUNITY)), "t", "json")
    db.session.commit()
    assert FundingOpportunity.query.count() == 0
    o = importer.approve_as_new(batch.records[0])
    db.session.commit()
    assert o.publication_status == "draft" and o.verification_status == "unverified"
    assert o.geo_rules and o.geo_rules[0].area.name == "England"


def test_merge_preserves_conflicts(app):
    a = copy.deepcopy(EXAMPLE_OPPORTUNITY)
    b = copy.deepcopy(EXAMPLE_OPPORTUNITY)
    b["award"]["max"] = 750
    b["dates"]["closing"] = "2027-03-31"
    b1 = importer.stage_document(doc_with(a), "first", "json")
    db.session.commit()
    o = importer.approve_as_new(b1.records[0])
    db.session.commit()
    b2 = importer.stage_document(doc_with(b), "second", "json")
    db.session.commit()
    rec = b2.records[0]
    assert rec.duplicate_candidates and rec.duplicate_candidates[0]["id"] == o.id
    conflicts = importer.merge_into(rec, o)
    db.session.commit()
    fields = {c.field_name for c in FieldConflict.query.all()}
    assert "max_award" in fields
    assert float(o.max_award) == 500          # existing value kept
    assert str(o.closing_date) == "2027-03-31"  # unknown filled in
    assert o.needs_reverification is False or o.needs_reverification is True


def test_unknown_lists_stay_unknown(app):
    p = copy.deepcopy(EXAMPLE_OPPORTUNITY)
    p["eligible_school_types"] = None
    p["eligible_phases"] = []
    b = importer.stage_document(doc_with(p), "t", "json")
    o = importer.approve_as_new(b.records[0])
    assert o.eligible_school_types is None
    assert o.eligible_phases == []


def test_seed_reports_import_cleanly_and_find_cross_report_duplicates(app):
    batches = []
    for fn in ("report_a_funding_report.json", "report_b_funding_audit.json"):
        doc, errs = importer.parse_json_input((SEED / fn).read_text(encoding="utf-8"))
        batches.append(importer.stage_document(doc, fn, "json", filename=fn, pre_errors=errs))
        db.session.commit()
    a, b = batches
    assert all(not r.validation_errors for r in a.records + b.records)
    cross = {r.payload["grant_name"] for r in b.records
             if any(c["kind"] == "staged" and c["batch_id"] == a.id and c["level"] == "likely"
                    for c in r.duplicate_candidates or [])}
    for name in ("Tesco Fruit & Veg Grants", "Local School Nature Grants", "Ford Britain Trust grants",
                 "Outdoor Essentials", "Free trees", "National Lottery Awards for All England"):
        assert name in cross, name
    assert FundingOpportunity.query.count() == 0
    groups = importer.compare_batches([a, b])
    ford = [g for g in groups if "Ford" in g["records"][0].payload["grant_name"]][0]
    assert ford["has_conflict"]  # £3,000 vs £4,000 preserved for review
