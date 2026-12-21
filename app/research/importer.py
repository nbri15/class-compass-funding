"""Manual research import: paste / JSON / CSV / PDF -> staging -> review -> approve/merge/reject.

Imported content is untrusted data. It is parsed as data only, displayed escaped, and never
published automatically. Approved records become DRAFT + UNVERIFIED opportunities.
"""
import csv
import io
import json
import re
from datetime import date, datetime
from decimal import Decimal

from ..extensions import db
from ..models import (EligibilityCriterion, FieldConflict, Funder, FundingCategory, FundingOpportunity,
                      GeographicArea, ImportBatch, ImportedRecord, OpportunityGeography, ResearchAgent,
                      VerificationRecord, utcnow)
from ..security import audit
from . import dedupe
from .schema import SCHEMA_VERSION, validate_document, validate_opportunity

# ------------------------------------------------------------------ parsing

def extract_json_text(text):
    """Pull a JSON object out of a pasted AI response (handles ```json fences and chatter)."""
    if not text:
        return None
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.S)
    if m:
        return m.group(1)
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end > start:
        return text[start:end + 1]
    return None


def parse_json_input(text):
    """Return (doc, errors)."""
    raw = extract_json_text(text)
    if raw is None:
        return None, [{"field": "(input)", "message": "No JSON object found. Paste the JSON block from the response."}]
    try:
        doc = json.loads(raw)
    except json.JSONDecodeError as e:
        return None, [{"field": "(input)", "message": f"Invalid JSON at line {e.lineno}, column {e.colno}: {e.msg}"}]
    if isinstance(doc, list):  # tolerate a bare list of opportunities
        doc = {"schema_version": SCHEMA_VERSION, "research_date": date.today().isoformat(), "opportunities": doc}
    return doc, []


CSV_COLUMNS = [
    "grant_name", "funder_name", "funder_type", "description", "programme_round",
    "award_min", "award_max", "award_type", "award_notes",
    "opening_date", "closing_date", "is_rolling", "date_notes", "status",
    "geo_scope", "geo_areas", "geo_excluded_areas", "geo_priority_areas", "geo_notes",
    "eligible_phases", "eligible_school_types", "eligible_applicant_types",
    "fsm_min_percent", "pp_min_percent", "deprivation", "deprivation_notes",
    "match_funding_required", "match_funding_notes", "eligible_expenditure", "excluded_expenditure",
    "ai_drafting", "third_party_writers", "writing_notes", "other_criteria", "categories", "workload",
    "official_source_url", "application_url", "evidence_url", "evidence_quote", "evidence_accessed",
    "researcher_confidence", "notes",
]


def csv_template():
    buf = io.StringIO()
    csv.writer(buf).writerow(CSV_COLUMNS)
    return buf.getvalue()


def _cell(row, k):
    v = (row.get(k) or "").strip()
    return v or None


def _list_cell(row, k):
    v = _cell(row, k)
    if v is None or v.lower() == "unknown":
        return None
    if v.lower() == "none":
        return []
    return [x.strip() for x in v.split("|") if x.strip()]


def _num_cell(row, k, errors, rown):
    v = _cell(row, k)
    if v is None or v.lower() == "unknown":
        return None
    try:
        return float(v.replace("£", "").replace(",", ""))
    except ValueError:
        errors.append({"field": f"row {rown}: {k}", "message": f"{v!r} is not a number"})
        return v


def _bool_cell(row, k):
    v = (_cell(row, k) or "").lower()
    return {"true": True, "yes": True, "false": False, "no": False}.get(v)


def parse_csv_input(text):
    """Convert CSV rows into the standard document shape. Returns (doc, errors)."""
    errors = []
    reader = csv.DictReader(io.StringIO(text))
    if not reader.fieldnames:
        return None, [{"field": "(csv)", "message": "CSV has no header row"}]
    missing = [c for c in ("grant_name", "funder_name", "status", "official_source_url") if c not in reader.fieldnames]
    if missing:
        return None, [{"field": "(csv header)", "message": f"Missing required columns: {', '.join(missing)}"}]
    unknown = [c for c in reader.fieldnames if c not in CSV_COLUMNS]
    if unknown:
        errors.append({"field": "(csv header)", "message": f"Ignored unknown columns: {', '.join(unknown)}"})
    opps = []
    for i, row in enumerate(reader, start=2):
        crit = [{"description": c, "requires_confirmation": True} for c in (_list_cell(row, "other_criteria") or [])]
        ev = []
        if _cell(row, "evidence_url"):
            ev.append({"url": _cell(row, "evidence_url"), "quote": _cell(row, "evidence_quote"),
                       "accessed": _cell(row, "evidence_accessed")})
        opps.append({
            "grant_name": _cell(row, "grant_name") or "",
            "funder_name": _cell(row, "funder_name") or "",
            "funder_type": _cell(row, "funder_type"),
            "description": _cell(row, "description"),
            "programme_round": _cell(row, "programme_round"),
            "award": {"min": _num_cell(row, "award_min", errors, i), "max": _num_cell(row, "award_max", errors, i),
                      "currency": "GBP", "type": _cell(row, "award_type") or "unknown",
                      "notes": _cell(row, "award_notes")},
            "dates": {"opening": _cell(row, "opening_date"), "closing": _cell(row, "closing_date"),
                      "is_rolling": _bool_cell(row, "is_rolling"), "notes": _cell(row, "date_notes")},
            "status": _cell(row, "status") or "unknown",
            "geography": {"scope": _cell(row, "geo_scope") or "unknown",
                          "areas": _list_cell(row, "geo_areas") or [],
                          "excluded_areas": _list_cell(row, "geo_excluded_areas") or [],
                          "priority_areas": _list_cell(row, "geo_priority_areas") or [],
                          "notes": _cell(row, "geo_notes")},
            "eligible_phases": _list_cell(row, "eligible_phases"),
            "eligible_school_types": _list_cell(row, "eligible_school_types"),
            "eligible_applicant_types": _list_cell(row, "eligible_applicant_types"),
            "fsm_pp_deprivation": {"fsm_min_percent": _num_cell(row, "fsm_min_percent", errors, i),
                                   "pp_min_percent": _num_cell(row, "pp_min_percent", errors, i),
                                   "deprivation": _cell(row, "deprivation") or "unknown",
                                   "notes": _cell(row, "deprivation_notes")},
            "match_funding": {"required": _cell(row, "match_funding_required") or "unknown",
                              "notes": _cell(row, "match_funding_notes")},
            "eligible_expenditure": _cell(row, "eligible_expenditure"),
            "excluded_expenditure": _cell(row, "excluded_expenditure"),
            "writing_restrictions": {"ai_drafting": _cell(row, "ai_drafting") or "unknown",
                                     "third_party_writers": _cell(row, "third_party_writers") or "unknown",
                                     "notes": _cell(row, "writing_notes")},
            "other_criteria": crit,
            "categories": _list_cell(row, "categories") or [],
            "workload": _cell(row, "workload"),
            "official_source_url": _cell(row, "official_source_url"),
            "application_url": _cell(row, "application_url"),
            "evidence": ev,
            "researcher_confidence": _cell(row, "researcher_confidence"),
            "notes": _cell(row, "notes"),
            "_row": i,
        })
    doc = {"schema_version": SCHEMA_VERSION, "research_date": date.today().isoformat(), "opportunities": opps}
    return doc, errors


def extract_pdf_text(pdf_bytes, max_chars=200_000):
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(pdf_bytes))
    parts = []
    for i, page in enumerate(reader.pages, start=1):
        parts.append(f"--- page {i} ---\n{page.extract_text() or ''}")
        if sum(len(p) for p in parts) > max_chars:
            parts.append("[truncated]")
            break
    return "\n".join(parts)


# ------------------------------------------------------------------ staging

def stage_document(doc, label, input_type, raw_content=None, filename=None, agent=None, user=None,
                   pre_errors=None, task=None):
    """Validate a research document and stage each opportunity. Never publishes anything."""
    pre_errors = pre_errors or []
    batch = ImportBatch(label=label, input_type=input_type, filename=filename, raw_content=raw_content,
                        agent_id=agent.id if agent else None, task_id=task.id if task else None,
                        created_by_id=user.id if user else None, status="in_review")
    db.session.add(batch)

    if doc is None:
        batch.status = "failed"
        batch.errors = pre_errors
        db.session.flush()
        return batch

    top_level = [e for e in validate_document({k: v for k, v in doc.items() if k != "opportunities"}
                                              | {"opportunities": []})]
    batch.errors = pre_errors + top_level
    try:
        batch.research_date = date.fromisoformat(doc.get("research_date"))
    except (TypeError, ValueError):
        batch.research_date = None
    batch.scope = doc.get("research_scope")
    batch.coverage_notes = doc.get("coverage_notes")
    if not batch.agent_id and doc.get("agent"):
        a = ResearchAgent.query.filter_by(key=doc["agent"]).first()
        batch.agent_id = a.id if a else None
    db.session.flush()

    existing = FundingOpportunity.query.all()
    staged_pool = ImportedRecord.query.filter(ImportedRecord.batch_id != batch.id).all()
    new_rows = []
    for idx, opp in enumerate(doc.get("opportunities") or []):
        if not isinstance(opp, dict):
            batch.errors = batch.errors + [{"field": f"opportunities[{idx}]", "message": "must be an object"}]
            continue
        row_no = opp.pop("_row", idx + 1)
        errs = validate_opportunity(opp)
        cands = dedupe.find_candidates(opp, existing, staged_pool + new_rows)
        rec = ImportedRecord(batch=batch, row_number=row_no, payload=opp, validation_errors=errs,
                             duplicate_candidates=cands)
        db.session.add(rec)
        new_rows.append(rec)
    db.session.flush()
    # within-batch candidates reference ids that only exist after flush; recompute those
    for rec in new_rows:
        rec.duplicate_candidates = dedupe.find_candidates(
            rec.payload, existing, staged_pool + [r for r in new_rows if r.id != rec.id])

    for vr in doc.get("verification_results") or []:
        _stage_verification_result(vr, batch)

    if not new_rows and not doc.get("verification_results") and batch.errors:
        batch.status = "failed"
    audit("import.staged", batch, {"records": len(new_rows), "errors": len(batch.errors or [])},
          actor=None if user else "cli")
    return batch


def _stage_verification_result(vr, batch):
    """Verification agent output becomes an unaccepted proposal attached to the opportunity."""
    ref = vr.get("opportunity_ref")
    opp = None
    if isinstance(ref, int) or (isinstance(ref, str) and ref.isdigit()):
        opp = db.session.get(FundingOpportunity, int(ref))
    if opp is None:
        batch.errors = (batch.errors or []) + [{"field": "verification_results",
                                                "message": f"opportunity_ref {ref!r} not found"}]
        return
    db.session.add(VerificationRecord(
        opportunity=opp, agent_id=batch.agent_id, method="agent_import", outcome="proposed", accepted=False,
        fields_checked=vr.get("fields_checked"),
        notes=json.dumps({"reported_outcome": vr.get("outcome"), "discrepancies": vr.get("discrepancies"),
                          "notes": vr.get("notes")}, default=str),
        evidence_url=vr.get("evidence_url"), evidence_excerpt=vr.get("evidence_quote")))
    opp.needs_reverification = True


# ------------------------------------------------------------------ payload <-> opportunity

def _d(v):
    if v in (None, ""):
        return None
    if isinstance(v, date):
        return v
    try:
        return date.fromisoformat(str(v))
    except ValueError:
        return None


def _money(v):
    if v is None or isinstance(v, str):
        return None
    return Decimal(str(v))


def resolve_areas(names):
    found, unmatched = [], []
    for n in names or []:
        refs = db.session.info.get("refs")
        a = refs["areas"].get(n.strip().lower()) if refs else GeographicArea.query.filter(
            db.func.lower(GeographicArea.name) == n.strip().lower()).first()
        (found if a else unmatched).append(a or n)
    return found, unmatched


SCOPE_DEFAULT_AREA = {"uk": "United Kingdom", "gb": "Great Britain", "england": "England"}


def get_or_create_funder(name, funder_type=None):
    best, best_score = None, 0
    refs = db.session.info.get("refs")
    for f in (refs["funders"] if refs else Funder.query.all()):
        s = dedupe._ratio(name, f.name)
        if s > best_score:
            best, best_score = f, s
    if best and best_score >= 0.92:
        return best
    f = Funder(name=name, funder_type=funder_type or "unknown")
    db.session.add(f)
    db.session.flush()
    if refs:
        refs["funders"].append(f)
    return f


def build_opportunity(payload, batch=None):
    p = payload
    funder = get_or_create_funder(p["funder_name"], p.get("funder_type"))
    o = FundingOpportunity(name=p["grant_name"], funder=funder, verification_status="unverified",
                           publication_status="draft")
    db.session.add(o)
    apply_payload(o, p, only_unknown=False)
    o.programme_key = dedupe.norm(f"{funder.name} {p['grant_name']}")[:255]
    if batch is not None:
        o.origin_batch_id = batch.id
        o.discovered_by_agent_id = batch.agent_id
    db.session.add(o)
    db.session.flush()
    return o


def apply_payload(o, p, only_unknown=False):
    """Copy payload fields onto an opportunity. only_unknown=True fills gaps without overwriting."""
    award = p.get("award") or {}
    dates = p.get("dates") or {}
    geo = p.get("geography") or {}
    dep = p.get("fsm_pp_deprivation") or {}
    mf = p.get("match_funding") or {}
    wr = p.get("writing_restrictions") or {}

    mapping = {
        "description": p.get("description"),
        "round_label": p.get("programme_round"),
        "min_award": _money(award.get("min")),
        "max_award": _money(award.get("max")),
        "award_type": award.get("type") or "unknown",
        "award_notes": award.get("notes"),
        "opening_date": _d(dates.get("opening")),
        "closing_date": _d(dates.get("closing")),
        "is_rolling": dates.get("is_rolling"),
        "date_notes": dates.get("notes"),
        "status": p.get("status") or "unknown",
        "geographic_scope": geo.get("scope") or "unknown",
        "geographic_notes": geo.get("notes"),
        "eligible_phases": p.get("eligible_phases"),
        "eligible_school_types": p.get("eligible_school_types"),
        "eligible_applicant_types": p.get("eligible_applicant_types"),
        "fsm_min_percent": _money(dep.get("fsm_min_percent")),
        "pp_min_percent": _money(dep.get("pp_min_percent")),
        "deprivation": dep.get("deprivation") or "unknown",
        "deprivation_notes": dep.get("notes"),
        "match_funding_required": mf.get("required") or "unknown",
        "match_funding_notes": mf.get("notes"),
        "eligible_expenditure": p.get("eligible_expenditure"),
        "excluded_expenditure": p.get("excluded_expenditure"),
        "ai_drafting_policy": wr.get("ai_drafting") or "unknown",
        "third_party_writing_policy": wr.get("third_party_writers") or "unknown",
        "writing_policy_notes": wr.get("notes"),
        "source_url": p.get("official_source_url"),
        "application_url": p.get("application_url"),
        "workload": p.get("workload"),
    }
    for field, val in mapping.items():
        if only_unknown and not is_unknown(getattr(o, field)):
            continue
        if only_unknown and is_unknown(val):
            continue
        setattr(o, field, val)

    # evidence accumulates
    o.evidence = (o.evidence or []) + [e for e in (p.get("evidence") or []) if e not in (o.evidence or [])]

    # categories accumulate
    for slug in p.get("categories") or []:
        refs = db.session.info.get("refs")
        c = refs["categories"].get(slug) if refs else FundingCategory.query.filter_by(slug=slug).first()
        if c and c not in o.categories:
            o.categories.append(c)

    # geography rules: add only if none exist yet (merges record conflicts instead)
    if not o.geo_rules:
        names = list(geo.get("areas") or [])
        if not names and SCOPE_DEFAULT_AREA.get(geo.get("scope")):
            names = [SCOPE_DEFAULT_AREA[geo["scope"]]]
        for rule, lst in (("include", names), ("exclude", geo.get("excluded_areas")),
                          ("priority", geo.get("priority_areas"))):
            found, unmatched = resolve_areas(lst)
            for a in found:
                o.geo_rules.append(OpportunityGeography(area=a, rule=rule))
            if unmatched:
                note = f"Unmatched {rule} area(s): {', '.join(unmatched)}"
                o.geographic_notes = f"{o.geographic_notes}\n{note}" if o.geographic_notes else note
                if rule == "include":
                    o.criteria.append(EligibilityCriterion(
                        description=f"Check geographic eligibility: {', '.join(unmatched)}",
                        requires_confirmation=True))

    existing_crit = {c.description for c in o.criteria}
    for c in p.get("other_criteria") or []:
        if c.get("description") and c["description"] not in existing_crit:
            o.criteria.append(EligibilityCriterion(description=c["description"],
                                                   requires_confirmation=c.get("requires_confirmation", True)))


def is_unknown(v):
    return v is None or v == "" or v == "unknown"


COMPARE_FIELDS = [
    ("min_award", lambda p: (p.get("award") or {}).get("min")),
    ("max_award", lambda p: (p.get("award") or {}).get("max")),
    ("award_type", lambda p: (p.get("award") or {}).get("type")),
    ("opening_date", lambda p: (p.get("dates") or {}).get("opening")),
    ("closing_date", lambda p: (p.get("dates") or {}).get("closing")),
    ("status", lambda p: p.get("status")),
    ("geographic_scope", lambda p: (p.get("geography") or {}).get("scope")),
    ("eligible_applicant_types", lambda p: p.get("eligible_applicant_types")),
    ("eligible_phases", lambda p: p.get("eligible_phases")),
    ("fsm_min_percent", lambda p: (p.get("fsm_pp_deprivation") or {}).get("fsm_min_percent")),
    ("deprivation", lambda p: (p.get("fsm_pp_deprivation") or {}).get("deprivation")),
    ("match_funding_required", lambda p: (p.get("match_funding") or {}).get("required")),
    ("ai_drafting_policy", lambda p: (p.get("writing_restrictions") or {}).get("ai_drafting")),
    ("third_party_writing_policy", lambda p: (p.get("writing_restrictions") or {}).get("third_party_writers")),
    ("source_url", lambda p: p.get("official_source_url")),
]


def _canon(v):
    if v is None or v == "unknown":
        return None
    if isinstance(v, Decimal):
        v = float(v)
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if isinstance(v, (date, datetime)):
        return v.isoformat()[:10]
    if isinstance(v, list):
        return sorted(str(x) for x in v)
    return v


def payload_value(field, p):
    for f, getter in COMPARE_FIELDS:
        if f == field:
            return getter(p)
    return None


def diff_against(o, p):
    """Fields where both sides are known and differ."""
    out = []
    for field, getter in COMPARE_FIELDS:
        a, b = _canon(getattr(o, field)), _canon(getter(p))
        if a is not None and b is not None and a != b:
            out.append((field, a, b))
    return out


# ------------------------------------------------------------------ review actions

def approve_as_new(rec, user=None):
    if rec.validation_errors:
        raise ValueError("Fix validation errors before approving.")
    o = build_opportunity(dict(rec.payload), rec.batch)
    rec.status = "approved"
    rec.resulting_opportunity = o
    audit("import.approved_new", o, {"record": rec.id, "batch": rec.batch_id})
    return o


def merge_into(rec, opp, user=None):
    """Merge a staged record into an existing opportunity. Fills unknowns; preserves conflicts."""
    if rec.validation_errors:
        raise ValueError("Fix validation errors before merging.")
    p = rec.payload
    src = f"Import batch {rec.batch_id} ({rec.batch.label})"
    conflicts = diff_against(opp, p)
    for field, cur, other in conflicts:
        db.session.add(FieldConflict(opportunity=opp, field_name=field,
                                     current_value=json.dumps(cur, default=str),
                                     current_source="Current record",
                                     other_value=json.dumps(other, default=str), other_source=src))
    # Older research never fills gaps in a newer check: "not published" today beats last round's date.
    origin = db.session.get(ImportBatch, opp.origin_batch_id) if opp.origin_batch_id else None
    older = bool(origin and origin.research_date and rec.batch.research_date
                 and rec.batch.research_date < origin.research_date)
    if not older:
        apply_payload(opp, p, only_unknown=True)
    if conflicts or opp.verification_status == "verified":
        opp.needs_reverification = True
    if conflicts and opp.verification_status == "verified":
        opp.verification_status = "disputed"
    rec.status = "merged"
    rec.resulting_opportunity = opp
    audit("import.merged", opp, {"record": rec.id, "conflicts": [c[0] for c in conflicts]})
    return conflicts


def _likely_opportunity(rec, opps):
    c = next((c for c in dedupe.find_candidates(rec.payload, opps) if c["level"] == "likely"), None)
    return next((o for o in opps if o.id == c["id"]), None) if c else None


def bulk_approve(records, user=None):
    """bulk approval with reference data loaded once (see _bulk_approve)."""
    db.session.info["refs"] = {
        "categories": {c.slug: c for c in FundingCategory.query.all()},
        "areas": {a.name.lower(): a for a in GeographicArea.query.all()},
        "funders": Funder.query.all(),
        "batches": ImportBatch.query.all(),  # held so later lookups come from memory
    }
    try:
        with db.session.no_autoflush:
            return _bulk_approve(records, user)
    finally:
        db.session.info.pop("refs", None)


def _bulk_approve(records, user=None):
    """Approve several staged records at once.

    A record that is a likely copy of an existing opportunity is merged into it. Pending likely copies in
    OTHER imports are then merged too. Differences are kept as conflicts; nothing is verified or published.
    Records with errors, or that look like a second entry within the same import, are left for manual review.
    """
    opps = FundingOpportunity.query.all()
    sources = {o.id: {o.origin_batch_id} for o in opps}
    result = {"created": [], "merged": 0, "conflicts": 0, "skipped": []}
    touched = {}

    def merge(rec, opp):
        result["conflicts"] += len(merge_into(rec, opp, user))
        result["merged"] += 1
        sources[opp.id].add(rec.batch_id)
        touched[opp.id] = opp

    for rec in records:
        if rec.status != "pending":
            continue
        if rec.validation_errors:
            result["skipped"].append(rec)
            continue
        match = _likely_opportunity(rec, opps)
        if match is None:
            o = approve_as_new(rec, user)
            opps.append(o)
            sources[o.id] = {rec.batch_id}
            touched[o.id] = o
            result["created"].append(o)
        elif rec.batch_id in sources[match.id]:
            result["skipped"].append(rec)
        else:
            merge(rec, match)

    chosen = {r.id for r in records}
    for rec in ImportedRecord.query.filter_by(status="pending").order_by(ImportedRecord.id).all():
        if rec.id in chosen or rec.validation_errors:
            continue
        match = _likely_opportunity(rec, list(touched.values()))
        if match is not None and rec.batch_id not in sources[match.id]:
            merge(rec, match)
    db.session.flush()
    for b in ImportBatch.query.filter_by(status="in_review").all():
        refresh_batch_status(b)
    return result


def reject(rec, note=None):
    rec.status = "rejected"
    rec.review_notes = note
    audit("import.rejected", rec, {"note": note})


def duplicate_pool():
    """Everything a pending record can duplicate, as it stands now.

    Approved and merged records are represented by the opportunity they became, so a later copy can be
    merged into it. Rejected records are ignored.
    """
    return FundingOpportunity.query.all(), ImportedRecord.query.filter_by(status="pending").all()


def current_candidates(rec, pool=None):
    opps, staged = pool or duplicate_pool()
    return dedupe.find_candidates(rec.payload, opps, [r for r in staged if r.id != rec.id])


def update_record_payload(rec, new_payload):
    """Admin edited the staged JSON; re-validate and re-check duplicates."""
    rec.payload = new_payload
    rec.validation_errors = validate_opportunity(new_payload)
    rec.duplicate_candidates = current_candidates(rec)
    audit("import.record_edited", rec)


def refresh_batch_status(batch):
    if batch.records and all(r.status != "pending" for r in batch.records):
        batch.status = "completed"
        batch.updated_at = utcnow()


def compare_batches(batches):
    """Group records across research sessions and show per-field values side by side."""
    recs = [r for b in batches for r in b.records]
    groups = []
    used = set()
    for r in recs:
        if r.id in used:
            continue
        group = [r]
        used.add(r.id)
        for other in recs:
            if other.id in used or other.batch_id == r.batch_id:
                continue
            p, q = r.payload, other.payload
            s = dedupe.similarity(p.get("grant_name"), p.get("funder_name"), p.get("official_source_url"),
                                  q.get("grant_name"), q.get("funder_name"), q.get("official_source_url"))
            if s >= dedupe.POSSIBLE:
                group.append(other)
                used.add(other.id)
        rows = []
        for field, getter in COMPARE_FIELDS:
            vals = {g.batch_id: _canon(getter(g.payload)) for g in group}
            known = {json.dumps(v, default=str) for v in vals.values() if v is not None}
            rows.append({"field": field, "values": vals, "conflict": len(known) > 1})
        groups.append({"records": group, "rows": rows,
                       "found_by": sorted({g.batch_id for g in group}),
                       "has_conflict": any(x["conflict"] for x in rows)})
    groups.sort(key=lambda g: (-len(g["found_by"]), g["records"][0].payload.get("funder_name") or ""))
    return groups
