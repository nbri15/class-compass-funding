"""School profile helpers and GIAS (Get Information About Schools) CSV import.

The official daily CSV (Open Government Licence) is either fetched by the site itself or uploaded from
https://get-information-schools.service.gov.uk/Downloads ("State-funded school fields"). School-level fields
only: no pupil records are ever stored.
"""
import csv
import io
from datetime import date, timedelta

import requests
from urllib3.exceptions import HTTPError

from .extensions import db
from .models import GeographicArea, School, Setting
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


GIAS_BASE = "https://ea-edubase-api-prod.azurewebsites.net/edubase/downloads/public/"
GIAS_FILES = ("edubaseallstatefunded", "edubasealldata")
PRIMARY_PHASES = {"primary", "middle deemed primary"}


class GiasUnavailable(Exception):
    pass


def _whole(v):
    return int(v) if v.isdigit() else None


def _percent(v):
    v = v.rstrip("%")
    return float(v) if v.replace(".", "", 1).isdigit() else None


CONVERT = {
    "name": ("name", lambda v: v or None),
    "urn": ("urn", lambda v: v or None),
    "postcode": ("postcode", lambda v: v.upper() or None),
    "local_authority": ("la", lambda v: v or None),
    "district": ("district", lambda v: v or None),
    "phase": ("phase", lambda v: GIAS_PHASE_MAP.get(v.lower())),
    "school_type": ("type", lambda v: GIAS_TYPE_MAP.get(v.lower(), "other") if v else None),
    "pupils": ("pupils", _whole),
    "fsm_percent": ("fsm_pct", _percent),
    "religious_character": ("religion", lambda v: None if v.lower() in ("", "does not apply", "none") else v),
}


def import_gias_csv(text, only_open=True, la_filter=None, limit=None, primary_only=False, source=None):
    """Upsert schools by URN from CSV text or an open text stream. Returns (created, updated, skipped, errors).

    Never overwrites a detail the school supplied, and never replaces a known value with a blank.
    """
    reader = csv.DictReader(io.StringIO(text) if isinstance(text, str) else text)
    missing = [c for c in GIAS_COLS.values() if c not in (reader.fieldnames or [])]
    if missing:  # the government warns that columns can change: stop rather than import half a record
        return 0, 0, 0, [f"Missing GIAS columns: {', '.join(missing)}. Nothing was imported."]
    created = updated = skipped = 0
    errors = []
    source = source or f"GIAS file uploaded {date.today().isoformat()}"
    areas = {a.name.lower(): a for a in GeographicArea.query.all()}
    known = {s.urn: s for s in School.query.all() if s.urn}
    for i, row in enumerate(reader, start=2):
        if limit and created + updated >= limit:
            break
        cell = {k: (row.get(c) or "").strip() for k, c in GIAS_COLS.items()}
        if (only_open and cell["status"].lower().startswith(("closed", "proposed"))) \
                or (la_filter and cell["la"].lower() != la_filter.lower()) \
                or (primary_only and cell["phase"].lower() not in PRIMARY_PHASES):
            skipped += 1
            continue
        if not cell["urn"].isdigit() or not cell["name"]:
            errors.append(f"Row {i}: invalid URN or name ({cell['urn']!r})")
            continue
        s = known.get(cell["urn"])
        is_new = s is None
        if is_new:
            s = School(urn=cell["urn"], name=cell["name"], provenance={}, plan_code="free")
            db.session.add(s)
            known[s.urn] = s
        prov = dict(s.provenance or {})
        for field, (col, conv) in CONVERT.items():
            value = conv(cell[col])
            if value is None or prov.get(field, {}).get("basis") == "school_supplied":
                continue
            setattr(s, field, value)
            prov[field] = {"basis": "public_verified", "source": source, "recorded": date.today().isoformat()}
        s.provenance = prov
        area = areas.get((s.district or "").lower()) or areas.get((s.local_authority or "").lower())
        if area is not None:
            s.area = area
        created += is_new
        updated += not is_new
    return created, updated, skipped, errors


def fetch_gias(la="Lancashire", today=None, get=requests.get):
    """Fetch the latest official schools file and load one area's open primary schools.

    Tries the smaller state-funded file, then the full national one, for today and the three days before.
    """
    today = today or date.today()
    tried = []
    for back in range(4):  # each day's file appears during the morning
        day = today - timedelta(days=back)
        for name in GIAS_FILES:
            try:
                r = get(f"{GIAS_BASE}{name}{day:%Y%m%d}.csv", stream=True, timeout=(10, 60), allow_redirects=False,
                        headers={"User-Agent": "ClassCompassFunding/1.0"})
            except requests.RequestException as e:
                raise GiasUnavailable(f"could not reach the government site ({e.__class__.__name__})")
            with r:
                if r.status_code != 200:
                    tried.append(f"{name}{day:%Y%m%d}: {r.status_code}")
                    continue
                r.raw.decode_content = True
                r.raw.auto_close = False  # else the stream closes at the end, before the reader has finished
                stream = io.TextIOWrapper(r.raw, encoding="cp1252", errors="replace", newline="")
                try:
                    result = import_gias_csv(stream, la_filter=la, primary_only=True, source=f"GIAS, {day:%d %b %Y}")
                except (OSError, ValueError, csv.Error, HTTPError) as e:
                    db.session.rollback()
                    raise GiasUnavailable(f"the download broke off ({e.__class__.__name__})")
            if result[0] or result[1]:
                Setting.set(f"gias_loaded:{la.lower()}", today.isoformat())
                return result
            tried.append(f"{name}{day:%Y%m%d}: " + (result[3][0] if result[3] else f"no open primaries for {la}"))
    raise GiasUnavailable("no usable schools file. " + "; ".join(tried)[:600])
