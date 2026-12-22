"""Deterministic funding matching engine. No AI, no probabilities.

Each grant is researched once centrally; this engine matches it against every school profile.

Classification order:
  ineligible    – any hard rule fails (expired/closed, wrong geography, phase, type, applicant,
                  FSM/PP below threshold)
  upcoming      – passes known rules but is not open yet
  further_info  – a hard rule cannot be checked because data is unknown (grant OR school side)
  potential     – passes hard rules but needs confirmation (PTA route, extra criteria,
                  deprivation-weighted, unverified record)
  strong        – passes every hard rule with known data, verified, applies to school directly
"""
from datetime import date

from .extensions import db
from .models import FundingOpportunity, School, SchoolMatch, utcnow

RULES_VERSION = "rules-1.0"


class Result:
    def __init__(self):
        self.reasons, self.missing, self.blockers, self.cautions = [], [], [], []
        self.upcoming = False

    def classification(self):
        if self.blockers:
            return "ineligible"
        if self.upcoming:
            return "upcoming"
        if self.missing:
            return "further_info"
        if self.cautions:
            return "potential"
        return "strong"

    def as_dict(self):
        return {"classification": self.classification(), "reasons": self.reasons + self.cautions,
                "missing": self.missing, "blockers": self.blockers}


def _school_area_ids(school):
    return school.area.lineage_ids() if school.area else set()


def evaluate(school: School, opp: FundingOpportunity, today: date | None = None) -> Result:
    today = today or date.today()
    r = Result()

    # ---- availability (dates and status)
    if opp.status == "discontinued":
        r.blockers.append("Programme has been discontinued.")
    elif opp.closing_date and opp.closing_date < today:
        r.blockers.append(f"Closed on {opp.closing_date:%d %b %Y}; not currently available.")
    elif opp.status == "closed":
        r.blockers.append("Currently closed. Will be re-checked when a new round is announced.")
    elif opp.opening_date and opp.opening_date > today:
        r.upcoming = True
        r.reasons.append(f"Opens {opp.opening_date:%d %b %Y}.")
    elif opp.status == "upcoming":
        r.upcoming = True
        r.reasons.append("Next round expected" + (f": {opp.date_notes}" if opp.date_notes else "."))
    elif opp.status == "unknown":
        r.missing.append("Current status (open/closed) is unknown.")
    else:
        if opp.closing_date:
            r.reasons.append(f"Open; closes {opp.closing_date:%d %b %Y}.")
        elif opp.is_rolling or opp.status == "rolling":
            r.reasons.append("Rolling programme.")
        else:
            r.cautions.append("Closing date not published" + (f" ({opp.date_notes})" if opp.date_notes else "."))

    # ---- geography
    includes = [g for g in opp.geo_rules if g.rule == "include"]
    excludes = [g for g in opp.geo_rules if g.rule == "exclude"]
    priority = [g for g in opp.geo_rules if g.rule == "priority"]
    school_areas = _school_area_ids(school)
    if not includes:
        r.missing.append("Geographic eligibility not recorded for this grant.")
    elif not school_areas:
        r.missing.append("School location (area) not recorded.")
    else:
        if any(g.area_id in school_areas for g in excludes):
            r.blockers.append("School's area is excluded by the funder.")
        elif any(g.area_id in school_areas for g in includes):
            names = ", ".join(sorted({g.area.name for g in includes if g.area_id in school_areas}))
            r.reasons.append(f"Covers the school's area ({names}).")
        else:
            names = ", ".join(sorted(g.area.name for g in includes))
            r.blockers.append(f"Restricted to {names}; school is outside this area.")
        if priority and not any(g.area_id in school_areas for g in priority):
            r.cautions.append("Funder prioritises other areas (" +
                              ", ".join(sorted(g.area.name for g in priority)) + ").")

    # ---- phase
    if opp.eligible_phases is None:
        r.missing.append("Eligible school phases not recorded.")
    elif school.phase is None:
        r.missing.append("School phase not recorded.")
    elif opp.eligible_phases and school.phase not in opp.eligible_phases:
        r.blockers.append(f"Phase '{school.phase}' not eligible ({', '.join(opp.eligible_phases)}).")

    # ---- school type (unknown type list is a soft gap: most funders do not restrict by type)
    if opp.eligible_school_types:
        if school.school_type is None:
            r.missing.append("School type not recorded.")
        elif school.school_type not in opp.eligible_school_types:
            r.blockers.append(f"School type '{school.school_type}' not eligible.")

    # ---- applicant type
    apps = opp.eligible_applicant_types
    if apps is None:
        r.missing.append("Eligible applicant types (school / PTA / charity) not recorded.")
    elif "school" in apps:
        r.reasons.append("The school can apply directly.")
    elif "pta" in apps:
        if school.has_pta is True:
            r.cautions.append("Not available to the school directly: the PTA/Friends group must apply.")
        elif school.has_pta is None:
            r.missing.append("PTA-only grant: confirm whether the school has a constituted PTA/Friends group.")
        else:
            r.blockers.append("PTA-only grant and the school has no PTA.")
    elif "church" in apps or "community_group" in apps or "charity" in apps:
        r.blockers.append("Not available to schools directly (applicants: " + ", ".join(apps) +
                          "). A partner organisation would need to apply.")
    else:
        r.blockers.append("Schools are not eligible applicants.")

    # ---- FSM / PP thresholds (hard)
    if opp.fsm_min_percent is not None:
        if school.fsm_percent is None:
            r.missing.append(f"Requires at least {opp.fsm_min_percent}% FSM; school FSM % not recorded.")
        elif school.fsm_percent < opp.fsm_min_percent:
            r.blockers.append(f"Requires at least {opp.fsm_min_percent}% FSM; school has {school.fsm_percent}%.")
        else:
            r.reasons.append(f"Meets FSM threshold ({school.fsm_percent}% ≥ {opp.fsm_min_percent}%).")
    if opp.pp_min_percent is not None:
        if school.pp_percent is None:
            r.missing.append(f"Requires at least {opp.pp_min_percent}% Pupil Premium; school PP % not recorded.")
        elif school.pp_percent < opp.pp_min_percent:
            r.blockers.append(f"Requires at least {opp.pp_min_percent}% Pupil Premium; school has "
                              f"{school.pp_percent}%.")
        else:
            r.reasons.append(f"Meets Pupil Premium threshold ({school.pp_percent}% ≥ {opp.pp_min_percent}%).")
    if opp.deprivation == "required":
        r.missing.append("Funder requires deprivation evidence; confirm the school qualifies.")
    elif opp.deprivation == "priority":
        r.cautions.append("Funder prioritises disadvantaged schools/areas — a weaker fit for low-FSM schools "
                          "(not an exclusion).")

    # ---- extra criteria
    for c in opp.criteria:
        if c.requires_confirmation:
            r.cautions.append(f"Check: {c.description}")

    # ---- record quality
    if opp.verification_status != "verified":
        r.cautions.append("This grant record has not been verified against the official source yet.")
    if opp.open_conflicts:
        r.cautions.append(f"{len(opp.open_conflicts)} unresolved conflicting detail(s) in our record.")
    if opp.match_funding_required == "yes":
        r.cautions.append("Match funding required" + (f": {opp.match_funding_notes}" if opp.match_funding_notes
                                                      else "."))
    return r


def match_school(school, opportunities=None, today=None, persist=True):
    opportunities = opportunities if opportunities is not None else FundingOpportunity.query.filter(
        FundingOpportunity.publication_status != "archived",
        FundingOpportunity.verification_status != "rejected").all()
    out = []
    existing = {m.opportunity_id: m for m in SchoolMatch.query.filter_by(school_id=school.id).all()} if persist else {}
    for o in opportunities:
        res = evaluate(school, o, today)
        d = res.as_dict()
        out.append((o, d))
        if persist:
            m = existing.get(o.id) or SchoolMatch(school_id=school.id, opportunity_id=o.id)
            m.classification = d["classification"]
            m.reasons, m.missing_info, m.blockers = d["reasons"], d["missing"], d["blockers"]
            m.computed_at = utcnow()
            m.rules_version = RULES_VERSION
            db.session.add(m)
    return out


def live_opportunities():
    """What schools can see: published and verified."""
    return FundingOpportunity.query.filter_by(publication_status="published", verification_status="verified").all()


def profile_gaps(school):
    """Details still needed for reliable matching, in plain words."""
    checks = [("area", school.area_id), ("phase", school.phase), ("FSM %", school.fsm_percent),
              ("Pupil Premium %", school.pp_percent), ("PTA", school.has_pta)]
    return [label for label, value in checks if value is None]


def summarise(schools, opps=None, today=None):
    """Match counts for many schools at once, worked out now. {school_id: {matches, upcoming, further, no}}"""
    from .models import GeographicArea
    areas = GeographicArea.query.all()  # noqa: F841  held so each school's area chain comes from memory
    opps = live_opportunities() if opps is None else opps
    out = {}
    for s in schools:
        n = {"matches": 0, "upcoming": 0, "further": 0, "no": 0}
        for o in opps:
            c = evaluate(s, o, today).classification()
            n[{"strong": "matches", "potential": "matches", "upcoming": "upcoming",
               "further_info": "further"}.get(c, "no")] += 1
        out[s.id] = n
    return out


def match_all_schools(today=None):
    opps = FundingOpportunity.query.filter(FundingOpportunity.publication_status != "archived",
                                           FundingOpportunity.verification_status != "rejected").all()
    n = 0
    for s in School.query.all():
        match_school(s, opps, today)
        n += 1
    return n
