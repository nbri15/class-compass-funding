"""School profile helpers and GIAS (Get Information About Schools) CSV import.

GIAS offers a downloadable establishment CSV ("edubasealldata"). Download it yourself from
https://get-information-schools.service.gov.uk/Downloads and upload it here; we import school-level
fields only. No pupil records are ever stored.
"""
import csv
import io
from datetime import date

from .extensions import db
from .models import GeographicArea, School
from .vocab import GIAS_PHASE_MAP, GIAS_TYPE_MAP

GIAS_COLS = {
    "urn": "URN", "name": "EstablishmentName", "postcode": "Postcode", "la": "LA (name)",
    "district": "DistrictAdministrative (name)", "phase": "PhaseOfEducation (name)",
    "type": "TypeOfEstablishment (name)", "pupils": "NumberOfPupils", "fsm_pct": "PercentageFSM",
    "religion": "ReligiousCharacter (name)", "status": "EstablishmentStatus (name)",
}

PROFILE_FIELDS = ["name", "urn", "postcode", "local_authority", "district", "phase", "school_type", "pupils",
                  "fsm_percent", "pp_percent", "religious_character", "has_pta", "pta_is_registered_charity",
                  "funding_priorities", "previous_funding", "other_eligibility_info"]


def set_field(school, field, value, basis, source):
    setattr(school, field, value)
    prov = dict(school.provenance or {})
    prov[field] = {"basis": basis, "source": source, "recorded": date.today().isoformat()}
    school.provenance = prov


def resolve_school_area(school):
    for name in (school.district, school.local_authority):
        if name:
            a = GeographicArea.query.filter(db.func.lower(GeographicArea.name) == name.lower()).first()
            if a:
                school.area = a
                return a
    return None


def import_gias_csv(text, only_open=True, la_filter=None, limit=None):
    """Upsert schools by URN. Returns (created, updated, skipped, errors)."""
    reader = csv.DictReader(io.StringIO(text))
    missing = [c for c in (GIAS_COLS["urn"], GIAS_COLS["name"]) if c not in (reader.fieldnames or [])]
    if missing:
        return 0, 0, 0, [f"Missing GIAS columns: {', '.join(missing)}"]
    created = updated = skipped = 0
    errors = []
    source = f"GIAS extract uploaded {date.today().isoformat()}"
    for i, row in enumerate(reader, start=2):
        if limit and created + updated >= limit:
            break
        if only_open and row.get(GIAS_COLS["status"], "Open").lower().startswith("closed"):
            skipped += 1
            continue
        la = (row.get(GIAS_COLS["la"]) or "").strip()
        if la_filter and la.lower() != la_filter.lower():
            skipped += 1
            continue
        urn = (row.get(GIAS_COLS["urn"]) or "").strip()
        if not urn.isdigit():
            errors.append(f"Row {i}: invalid URN {urn!r}")
            continue
        s = School.query.filter_by(urn=urn).first()
        is_new = s is None
        if is_new:
            s = School(urn=urn, name=row.get(GIAS_COLS["name"]).strip(), provenance={})
            db.session.add(s)
        set_field(s, "name", row.get(GIAS_COLS["name"]).strip(), "public_verified", source)
        set_field(s, "urn", urn, "public_verified", source)
        for field, col, conv in (
            ("postcode", "postcode", lambda v: v.upper() or None),
            ("local_authority", "la", lambda v: v or None),
            ("district", "district", lambda v: v or None),
            ("phase", "phase", lambda v: GIAS_PHASE_MAP.get(v.lower(), "other") if v else None),
            ("school_type", "type", lambda v: GIAS_TYPE_MAP.get(v.lower(), "other") if v else None),
            ("pupils", "pupils", lambda v: int(v) if v.isdigit() else None),
            ("fsm_percent", "fsm_pct", lambda v: float(v) if v.replace(".", "", 1).isdigit() else None),
            ("religious_character", "religion", lambda v: None if v.lower() in ("", "does not apply", "none")
             else v),
        ):
            raw = (row.get(GIAS_COLS[col]) or "").strip()
            set_field(s, field, conv(raw), "public_verified", source)
        resolve_school_area(s)
        created += is_new
        updated += not is_new
    return created, updated, skipped, errors
