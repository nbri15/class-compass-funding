"""Standard research output schema (v1.0) and field-level validation.

The same schema is embedded in every generated research prompt, so Claude (or any
other provider, or a plain script) returns data the importer understands.
"""
import re
from datetime import date

from jsonschema import Draft202012Validator

from .. import vocab

SCHEMA_VERSION = "1.0"

_nullable_str = {"type": ["string", "null"]}
_date = {"type": ["string", "null"], "pattern": r"^\d{4}-\d{2}-\d{2}$"}
_money = {"type": ["number", "null"], "minimum": 0}


def _enum(values, nullable=False):
    return {"enum": list(values) + ([None] if nullable else [])}


def _list_of(values):
    # null = unknown; [] = explicitly none
    return {"type": ["array", "null"], "items": {"enum": list(values)}, "uniqueItems": True}


OPPORTUNITY_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["grant_name", "funder_name", "status", "official_source_url", "evidence"],
    "properties": {
        "grant_name": {"type": "string", "minLength": 2, "maxLength": 255},
        "funder_name": {"type": "string", "minLength": 2, "maxLength": 255},
        "funder_type": _enum(vocab.FUNDER_TYPES, nullable=True),
        "description": _nullable_str,
        "programme_round": _nullable_str,
        "award": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "min": _money, "max": _money,
                "currency": {"enum": ["GBP", None]},
                "type": _enum(vocab.AWARD_TYPES),
                "notes": _nullable_str,
            },
        },
        "dates": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "opening": _date, "closing": _date,
                "is_rolling": {"type": ["boolean", "null"]},
                "notes": _nullable_str,
            },
        },
        "status": _enum(vocab.OPP_STATUSES),
        "geography": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "scope": _enum(vocab.GEO_SCOPES),
                "areas": {"type": "array", "items": {"type": "string"}},
                "excluded_areas": {"type": "array", "items": {"type": "string"}},
                "priority_areas": {"type": "array", "items": {"type": "string"}},
                "notes": _nullable_str,
            },
        },
        "eligible_phases": _list_of(vocab.PHASES),
        "eligible_school_types": _list_of(vocab.SCHOOL_TYPES),
        "eligible_applicant_types": _list_of(vocab.APPLICANT_TYPES),
        "fsm_pp_deprivation": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "fsm_min_percent": {"type": ["number", "null"], "minimum": 0, "maximum": 100},
                "pp_min_percent": {"type": ["number", "null"], "minimum": 0, "maximum": 100},
                "deprivation": _enum(vocab.DEPRIVATION),
                "notes": _nullable_str,
            },
        },
        "match_funding": {
            "type": "object", "additionalProperties": False,
            "properties": {"required": _enum(vocab.YES_NO_UNKNOWN), "notes": _nullable_str},
        },
        "eligible_expenditure": _nullable_str,
        "excluded_expenditure": _nullable_str,
        "writing_restrictions": {
            "type": "object", "additionalProperties": False,
            "properties": {
                "ai_drafting": _enum(vocab.AI_DRAFTING),
                "third_party_writers": _enum(vocab.THIRD_PARTY),
                "notes": _nullable_str,
            },
        },
        "other_criteria": {
            "type": "array",
            "items": {
                "type": "object", "additionalProperties": False, "required": ["description"],
                "properties": {"description": {"type": "string"}, "requires_confirmation": {"type": "boolean"}},
            },
        },
        "categories": {"type": "array", "items": {"enum": vocab.CATEGORY_SLUGS}},
        "workload": _enum(["low", "moderate", "high"], nullable=True),
        "official_source_url": {"type": ["string", "null"], "pattern": r"^https?://"},
        "application_url": {"type": ["string", "null"], "pattern": r"^https?://"},
        "evidence": {
            "type": "array",
            "items": {
                "type": "object", "additionalProperties": False, "required": ["url"],
                "properties": {
                    "url": {"type": "string", "pattern": r"^https?://|^report:"},
                    "quote": {"type": ["string", "null"], "maxLength": 400},
                    "accessed": _date,
                },
            },
        },
        "researcher_confidence": _enum(vocab.CONFIDENCE, nullable=True),
        "researcher_status_claim": _nullable_str,
        "conflicts_noted": _nullable_str,
        "notes": _nullable_str,
    },
}

VERIFICATION_RESULT_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["opportunity_ref", "outcome"],
    "properties": {
        "opportunity_ref": {"type": ["integer", "string"]},
        "outcome": {"enum": ["confirmed", "discrepancy", "expired", "not_found"]},
        "fields_checked": {"type": "array", "items": {"type": "string"}},
        "discrepancies": {
            "type": "array",
            "items": {
                "type": "object", "additionalProperties": False, "required": ["field"],
                "properties": {"field": {"type": "string"}, "recorded_value": {}, "official_value": {},
                               "note": _nullable_str},
            },
        },
        "evidence_url": {"type": ["string", "null"], "pattern": r"^https?://"},
        "evidence_quote": {"type": ["string", "null"], "maxLength": 400},
        "notes": _nullable_str,
    },
}

RESEARCH_OUTPUT_SCHEMA = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "title": "Class Compass Funding research output",
    "type": "object",
    "additionalProperties": False,
    "required": ["schema_version", "research_date", "opportunities"],
    "properties": {
        "schema_version": {"const": SCHEMA_VERSION},
        "agent": {"type": ["string", "null"]},
        "research_date": {"type": "string", "pattern": r"^\d{4}-\d{2}-\d{2}$"},
        "research_scope": {
            "type": "object",
            "properties": {
                "categories": {"type": "array", "items": {"type": "string"}},
                "areas": {"type": "array", "items": {"type": "string"}},
                "notes": _nullable_str,
            },
        },
        "sources_consulted": {
            "type": "array",
            "items": {"type": "object", "properties": {"url": {"type": "string"}, "title": _nullable_str,
                                                       "accessed": _date}},
        },
        "opportunities": {"type": "array", "items": OPPORTUNITY_SCHEMA},
        "verification_results": {"type": "array", "items": VERIFICATION_RESULT_SCHEMA},
        "coverage_notes": {
            "type": "object",
            "properties": {"gaps": {"type": "array", "items": {"type": "string"}},
                           "not_checked": {"type": "array", "items": {"type": "string"}}},
        },
    },
}

_validator = Draft202012Validator(RESEARCH_OUTPUT_SCHEMA)
_opp_validator = Draft202012Validator(OPPORTUNITY_SCHEMA)


def _path(error):
    parts = []
    for p in error.absolute_path:
        parts.append(f"[{p}]" if isinstance(p, int) else (("." if parts else "") + str(p)))
    return "".join(parts) or "(top level)"


def _friendly(error):
    v = error.validator
    if v == "pattern" and "\\d{4}" in str(error.validator_value):
        return f"{error.instance!r} is not a date in YYYY-MM-DD format"
    if v == "pattern":
        return f"{error.instance!r} must be a full URL starting http:// or https://"
    if v == "enum":
        allowed = ", ".join("null" if x is None else str(x) for x in error.validator_value)
        return f"{error.instance!r} is not allowed. Use one of: {allowed}"
    if v == "required":
        return error.message.replace("is a required property", "is required")
    if v == "additionalProperties":
        return error.message.replace("Additional properties are not allowed", "Unknown field(s)")
    return error.message


def validate_document(doc):
    """Return a list of {field, message} errors for a whole research document."""
    errs = [{"field": _path(e), "message": _friendly(e)}
            for e in sorted(_validator.iter_errors(doc), key=lambda e: list(e.absolute_path))]
    if isinstance(doc, dict):
        for i, opp in enumerate(doc.get("opportunities") or []):
            for m in semantic_checks(opp):
                errs.append({"field": f"opportunities[{i}].{m['field']}", "message": m["message"]})
    return errs


def validate_opportunity(opp):
    errs = [{"field": _path(e), "message": _friendly(e)}
            for e in sorted(_opp_validator.iter_errors(opp), key=lambda e: list(e.absolute_path))]
    return errs + semantic_checks(opp)


def semantic_checks(opp):
    """Checks JSON Schema cannot express."""
    out = []
    if not isinstance(opp, dict):
        return out
    award = opp.get("award") or {}
    mn, mx = award.get("min"), award.get("max")
    if isinstance(mn, (int, float)) and isinstance(mx, (int, float)) and mn > mx:
        out.append({"field": "award", "message": f"min ({mn}) is greater than max ({mx})"})
    dates = opp.get("dates") or {}
    o, c = _parse_date(dates.get("opening")), _parse_date(dates.get("closing"))
    for k in ("opening", "closing"):
        if dates.get(k) and _parse_date(dates.get(k)) is None and re.match(r"^\d{4}-\d{2}-\d{2}$", str(dates.get(k))):
            out.append({"field": f"dates.{k}", "message": f"{dates.get(k)!r} is not a real calendar date"})
    if o and c and o > c:
        out.append({"field": "dates", "message": "opening date is after closing date"})
    if opp.get("status") == "open" and c and c < date.today():
        out.append({"field": "status", "message": f"status is 'open' but closing date {c} has passed"})
    if not (opp.get("evidence") or []):
        out.append({"field": "evidence", "message": "at least one evidence item (official URL + short quote) is required"})
    return out


def _parse_date(v):
    if not v:
        return None
    try:
        return date.fromisoformat(str(v))
    except ValueError:
        return None


EXAMPLE_OPPORTUNITY = {
    "grant_name": "Example Outdoor Learning Grant",
    "funder_name": "Example Trust",
    "funder_type": "trust_foundation",
    "description": "Small grants for outdoor learning equipment in primary schools.",
    "programme_round": "2027 round 1",
    "award": {"min": None, "max": 500, "currency": "GBP", "type": "cash", "notes": None},
    "dates": {"opening": "2027-01-11", "closing": None, "is_rolling": False,
              "notes": "Funder says 'expected to open January'; no closing date published"},
    "status": "upcoming",
    "geography": {"scope": "england", "areas": ["England"], "excluded_areas": [], "priority_areas": [], "notes": None},
    "eligible_phases": ["primary", "special"],
    "eligible_school_types": None,
    "eligible_applicant_types": ["school"],
    "fsm_pp_deprivation": {"fsm_min_percent": None, "pp_min_percent": None, "deprivation": "priority",
                           "notes": "Prioritises schools in areas of high deprivation"},
    "match_funding": {"required": "unknown", "notes": None},
    "eligible_expenditure": "Outdoor clothing, grounds, transport to outdoor venues",
    "excluded_expenditure": None,
    "writing_restrictions": {"ai_drafting": "unknown", "third_party_writers": "unknown", "notes": None},
    "other_criteria": [{"description": "Must not have received this grant before", "requires_confirmation": True}],
    "categories": ["outdoor_learning", "equipment"],
    "workload": "low",
    "official_source_url": "https://www.example.org/grants",
    "application_url": None,
    "evidence": [{"url": "https://www.example.org/grants", "quote": "The next round is anticipated in January 2027",
                  "accessed": "2026-12-20"}],
    "researcher_confidence": "medium",
    "researcher_status_claim": None,
    "conflicts_noted": None,
    "notes": None,
}
