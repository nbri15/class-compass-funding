"""Reference data: geography, categories, agents, plans, the test school and candidate sources."""
from datetime import date

from .extensions import db
from .models import (FundingCategory, GeographicArea, Plan, ResearchAgent, ResearchSource, School, Setting)
from .research.prompts import DEFAULT_TEMPLATES
from .schools_import import resolve_school_area, set_field
from . import vocab

LANCS_DISTRICTS = ["Burnley", "Chorley", "Fylde", "Hyndburn", "Lancaster", "Pendle", "Preston", "Ribble Valley",
                   "Rossendale", "South Ribble", "West Lancashire", "Wyre"]
ENGLISH_REGIONS = ["North East", "North West", "Yorkshire and the Humber", "East Midlands", "West Midlands",
                   "East of England", "London", "South East", "South West"]
COVERAGE_PRIORITY = {"United Kingdom", "England", "North West", "Lancashire", "Ribble Valley", "Pendle",
                     "Burnley", "Hyndburn", "Preston"}


def _area(name, kind, parent=None, code=None):
    a = GeographicArea.query.filter_by(name=name).first()
    if a is None:
        a = GeographicArea(name=name, area_type=kind, parent=parent, code=code)
        db.session.add(a)
        db.session.flush()
    a.coverage_priority = name in COVERAGE_PRIORITY
    return a


def seed_geography():
    uk = _area("United Kingdom", "country")
    gb = _area("Great Britain", "other", uk)
    eng = _area("England", "nation", gb)
    _area("Scotland", "nation", gb)
    _area("Wales", "nation", gb)
    _area("Northern Ireland", "nation", uk)
    regions = {r: _area(r, "region", eng) for r in ENGLISH_REGIONS}
    nw = regions["North West"]
    lancs = _area("Lancashire", "county", nw, "888")
    for d in LANCS_DISTRICTS:
        _area(d, "district", lancs)
    _area("Blackburn with Darwen", "district", nw, "889")
    _area("Blackpool", "district", nw, "890")
    _area("Cumbria", "county", nw)
    gm = _area("Greater Manchester", "county", nw)
    _area("Bury", "district", gm)


def seed_categories():
    for slug, name in vocab.CATEGORIES:
        if not FundingCategory.query.filter_by(slug=slug).first():
            db.session.add(FundingCategory(slug=slug, name=name))
    db.session.flush()


AGENTS = [
    ("national", "Agent 1 — National funding researcher",
     "UK-wide and England-wide opportunities: government, major charities, lottery, national businesses.",
     ["general", "equipment", "community", "environment", "food"], 30),
    ("regional", "Agent 2 — Regional and local funding researcher",
     "Local authorities, community foundations, regional charities, local businesses, parish councils.",
     ["general", "community", "environment", "equipment"], 30),
    ("specialist", "Agent 3 — Specialist education researcher",
     "SEND, sport, trips, STEM, reading, maths, outdoor learning, technology, arts, music, wellbeing, "
     "disadvantaged children.",
     ["send", "sport", "trips", "stem", "reading", "maths", "outdoor_learning", "technology", "arts", "music",
      "dance", "wellbeing", "disadvantaged"], 30),
    ("verification", "Agent 4 — Funding verification agent",
     "Independently checks records against official funder sources; flags discrepancies.", [], 7),
    ("coverage", "Agent 5 — Research coverage auditor",
     "Finds categories, locations and sources not researched sufficiently and creates research tasks.", [], 14),
]


def seed_agents():
    for key, name, desc, cats, interval in AGENTS:
        a = ResearchAgent.query.filter_by(key=key).first()
        if a is None:
            a = ResearchAgent(key=key, name=name, description=desc, prompt_template=DEFAULT_TEMPLATES[key],
                              provider="manual", schedule_interval_days=interval, monthly_spend_limit_gbp=0)
            a.categories = FundingCategory.query.filter(FundingCategory.slug.in_(cats)).all()
            db.session.add(a)
    db.session.flush()


def seed_plans():
    features = {
        "free": ["General funding information"],
        "standard": ["Personalised funding matches", "Deadline alerts", "Weekly report"],
        "pro": ["Everything in Standard", "Enhanced reporting", "Permitted application support"],
        "mat": ["Multiple school accounts", "Trust-level overview"],
    }
    for code, name, price in vocab.PLANS:
        if db.session.get(Plan, code) is None:  # never overwrite prices edited in Settings
            db.session.add(Plan(code=code, name=name, annual_price_gbp=price, features=features[code]))
    if Setting.get("global_monthly_spend_limit_gbp") is None:
        Setting.set("global_monthly_spend_limit_gbp", "0")


CANDIDATE_SOURCES = [
    ("Community Foundation for Lancashire — open grants", "https://www.lancsfoundation.org.uk/grants",
     "funder_page", "Lancashire"),
    ("Ernest Cook Trust — grants", "https://www.ernestcooktrust.org.uk/grants", "funder_page", "United Kingdom"),
    ("National Lottery Awards for All England",
     "https://www.tnlcommunityfund.org.uk/funding/funding-programmes/national-lottery-awards-for-all-england",
     "funder_page", "England"),
    ("Woodland Trust — free trees for schools and communities",
     "https://www.woodlandtrust.org.uk/plant-trees/schools-and-communities/", "funder_page", "United Kingdom"),
    ("Tesco Fruit & Veg grants", "https://www.tescoplc.com/fruit-and-veg-grants", "funder_page", "United Kingdom"),
    ("Learning through Landscapes", "https://www.ltl.org.uk/", "funder_page", "United Kingdom"),
    ("Heidelberg Materials — Ribblesdale community page",
     "https://communities.heidelbergmaterials.co.uk/", "funder_page", "Ribble Valley"),
]


def seed_sources():
    for name, url, kind, area in CANDIDATE_SOURCES:
        if not ResearchSource.query.filter_by(url=url).first():
            a = GeographicArea.query.filter_by(name=area).first()
            db.session.add(ResearchSource(name=name, url=url, source_type=kind, area=a, approved=False,
                                          monitor_enabled=False, check_interval_hours=24,
                                          terms_notes="Candidate from initial reports. Check the site's terms "
                                                      "and robots.txt, then approve to enable monitoring."))


def seed_test_school():
    """Barrow URC Primary School — public, school-level data only (from GIAS via the two reports)."""
    s = School.query.filter_by(urn="119397").first()
    if s:
        return s
    s = School(name="Barrow URC Primary School", urn="119397", provenance={}, plan_code="free",
               pilot_access_until=date(2027, 7, 31))
    db.session.add(s)
    src = "GIAS record (as cited in both initial research reports, 20 Dec 2026)"
    set_field(s, "name", "Barrow URC Primary School", "public_verified", src)
    set_field(s, "urn", "119397", "public_verified", src)
    set_field(s, "postcode", "BB7 9AZ", "public_verified", src)
    set_field(s, "local_authority", "Lancashire", "public_verified", src)
    set_field(s, "district", "Ribble Valley", "inferred", "Inferred from ward (Wiswell & Barrow); not stated on GIAS")
    set_field(s, "phase", "primary", "public_verified", src)
    set_field(s, "school_type", "voluntary_controlled", "public_verified", src)
    set_field(s, "pupils", 206, "public_verified", src + ". CONFLICT: Ofsted Parent View shows 194 — confirm")
    set_field(s, "fsm_percent", 5.8, "public_verified", "GIAS: 12 FSM-eligible of 206 pupils (≈5.8%); school "
                                                         "equalities page reportedly 6.2% — confirm")
    set_field(s, "pp_percent", 5.9, "unverified", "Pupil Premium statement 2025-26 as read by one report "
                                                   "(205 pupils, 5.9% PP); the other report could not open it — confirm")
    set_field(s, "religious_character", "United Reformed Church", "public_verified", src)
    set_field(s, "has_pta", None, "unverified", "'Friends of Barrow School' mentioned; charity link not confirmed")
    s.notes = ("Test school. Data from public sources only. Open questions for the school: pupil number (206 vs "
               "194), current FSM %, PTA/FOBS status and charity number, land ownership for grounds/tree "
               "projects, funding priorities.")
    resolve_school_area(s)
    return s


def seed_all():
    seed_geography()
    seed_categories()
    seed_agents()
    seed_plans()
    seed_sources()
    seed_test_school()
    db.session.commit()
