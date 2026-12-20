"""Builds seed_data/*.json from the two initial Barrow URC research reports (20 Dec 2026).

Facts are transcribed from the reports only — nothing added. Where a report was unsure, the value is
null/"unknown" and the wording is kept in notes. These files are imported as REVIEW batches: nothing is
treated as open, suitable or verified until checked against the funder's own page.

Run:  python scripts/build_seed_data.py
"""
import json
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "seed_data"
D = "2026-12-20"


def opp(grant, funder, status, url=None, ev=None, **kw):
    o = {"grant_name": grant, "funder_name": funder, "status": status, "official_source_url": url,
         "evidence": ev or [{"url": url or kw.pop("_ref", "report:"), "quote": kw.pop("_quote", None),
                             "accessed": D}]}
    kw.pop("_ref", None)
    kw.pop("_quote", None)
    o.update(kw)
    return o


def award(mx=None, mn=None, typ="cash", notes=None):
    return {"min": mn, "max": mx, "currency": "GBP", "type": typ, "notes": notes}


def dates(o=None, c=None, rolling=None, notes=None):
    return {"opening": o, "closing": c, "is_rolling": rolling, "notes": notes}


def geo(scope, areas=(), notes=None, excluded=(), priority=()):
    return {"scope": scope, "areas": list(areas), "excluded_areas": list(excluded),
            "priority_areas": list(priority), "notes": notes}


def wr(ai="unknown", tp="unknown", notes=None):
    return {"ai_drafting": ai, "third_party_writers": tp, "notes": notes}


def crit(*texts):
    return [{"description": t, "requires_confirmation": True} for t in texts]


A_REF = "report:A"
B_REF = "report:B"

# ------------------------------------------------------------------ Report A (15-page "Funding Report")
report_a = [
    opp("Alice's WonderDance Foundation", "Community Foundation for Lancashire", "open",
        "https://www.lancsfoundation.org.uk/grants/alices-wonderdance-foundation",
        _quote="Grants of up to £2,000 are available for Community Organisations and Schools",
        funder_type="community_foundation",
        description="Access to dance: inclusive, affordable programmes with qualified teachers or coaches.",
        award=award(2000, notes="Separate fund of up to £250 for individuals"),
        dates=dates("2026-11-17", "2027-01-06", False, "Page updated 17 Nov 2026"),
        geography=geo("county", ["Lancashire"], "Lancashire (All Local Authority Areas)"),
        eligible_applicant_types=["school", "community_group"],
        match_funding={"required": "unknown", "notes": "None stated"},
        eligible_expenditure="Qualified dance teachers/coaches; speakers, mirrors, mats, shoes, costumes; dancewear "
                             "subsidies; transport; holiday dance events",
        excluded_expenditure="Costs already incurred; politically connected or exclusively religious activities; "
                             "reclaimable VAT; commercial ventures",
        writing_restrictions=wr(notes="Not stated (unverified)"),
        other_criteria=crit("Fewer than 3 unrelated trustees/directors/committee members is excluded — unclear "
                            "whether a maintained school's governing body satisfies this; phone CFL first",
                            "Documents: constitution, trustee list, accounts showing reserves, recent bank "
                            "statement, signed safeguarding policy"),
        categories=["dance", "arts", "wellbeing"], workload="moderate", researcher_confidence="high",
        researcher_status_claim="Verified 20 Dec 2026 from the funder page via subagent"),
    opp("Free Trees for Schools and Communities", "Woodland Trust", "open",
        "https://www.woodlandtrust.org.uk/plant-trees/schools-and-communities/",
        _quote="expected to close in January", funder_type="national_charity",
        award=award(typ="in_kind", notes="Packs of 15, 30, 105 or 420 saplings for March 2027 delivery; tree "
                                         "protection not included"),
        dates=dates(None, None, False, "Trust says 'expected to close in January'; GrantMatch and WCVS bulletin "
                                       "give 31 Jan 2027. Reply within eight weeks."),
        geography=geo("unknown"), eligible_applicant_types=["school"],
        other_criteria=crit("Landowner permission — a voluntary controlled site may be held by trustees",
                            "Some secondary listings say land must be publicly accessible"),
        categories=["environment", "outdoor_learning", "grounds"], workload="low", researcher_confidence="high",
        researcher_status_claim="Verified 20 Dec 2026 from the funder page"),
    opp("Tesco Fruit & Veg grants", "Tesco", "open", "https://www.tescoplc.com/fruit-and-veg-grants",
        _quote="apply for up to £1,500 for causes that improve access to healthy, nutritious food",
        funder_type="business", description="Successor to Tesco Stronger Starts; administered by Groundwork UK.",
        award=award(1500, notes="Customer blue-token vote every four months; £500, £1,000 or £1,500 — £1,500 is "
                                "a maximum"),
        dates=dates(None, None, None, "Closing date disputed: ACVO TSI lists 31/12/2026; The Charity Hub says "
                                      "official pages publish none. Shortlisting can take 12–18 months."),
        geography=geo("unknown"), eligible_applicant_types=["school", "charity", "community_group"],
        categories=["food", "wellbeing"], workload="low", researcher_confidence="medium",
        conflicts_noted="Closing date disputed between third-party listings"),
    opp("Outdoor Essentials Grant", "Ernest Cook Trust", "upcoming", "https://www.ernestcooktrust.org.uk/grants",
        _quote="The next round is anticipated in January 2027 and will be UK-wide.",
        funder_type="trust_foundation", award=award(500, 500, notes="£500 for primary schools"),
        dates=dates(None, None, False, "Closed; next round anticipated January 2027"),
        geography=geo("uk", ["United Kingdom"]), eligible_phases=["primary", "special"],
        eligible_applicant_types=["school"],
        fsm_pp_deprivation={"fsm_min_percent": None, "pp_min_percent": None, "deprivation": "priority",
                            "notes": "Prioritises schools with disadvantaged pupils / in areas of high deprivation "
                                     "that have not had this grant before"},
        eligible_expenditure="Grounds, transport to outdoor venues, outdoor clothing, outdoor-learning training",
        other_criteria=crit("PTAs must apply through the school", "Rounds have themes (e.g. transport or clothing)"),
        categories=["outdoor_learning", "equipment", "trips"], workload="low", researcher_confidence="high"),
    opp("Ribblesdale cement works community support", "Heidelberg Materials", "rolling",
        "https://communities.heidelbergmaterials.co.uk/en/sites/ribblesdale-cement-works-community-page",
        _quote="donations are prioritised to groups from those within a three-mile radius of Ribblesdale",
        funder_type="business",
        award=award(typ="mixed", notes="Discretionary money and materials; recent donations £199.80 to £1,500 "
                                       "(past awards, not a budget)"),
        dates=dates(rolling=True), geography=geo("radius", [], "Within three miles of Ribblesdale cement works, "
                                                              "Clitheroe (priority)"),
        eligible_applicant_types=["school", "community_group"],
        other_criteria=crit("Measure whether the school is inside the 3-mile priority radius (assumed roughly at "
                            "its edge)"),
        categories=["community", "grounds", "equipment"], workload="low", researcher_confidence="medium"),
    opp("Local School Nature Grants", "Learning through Landscapes", "upcoming", "https://www.ltl.org.uk/",
        _quote="2026 round ran 12 Jan–13 Mar 2026", funder_type="national_charity",
        award=award(500, typ="mixed", notes="£500 equipment package plus half-day staff training (non-cash)"),
        dates=dates(notes="2026 round ran 12 Jan–13 Mar 2026; next round not yet confirmed"),
        geography=geo("unknown"), eligible_applicant_types=["school"],
        categories=["outdoor_learning", "environment", "cpd"], workload="low", researcher_confidence="medium"),
    opp("National Lottery Awards for All England", "The National Lottery Community Fund", "rolling",
        "https://www.tnlcommunityfund.org.uk/funding/funding-programmes/national-lottery-awards-for-all-england",
        _quote="We do not accept applications written by private businesses, consultants or bid writers",
        funder_type="lottery", award=award(20000, 300),
        dates=dates(rolling=True, notes="Open to applications; decision in 16 weeks; projects up to 2 years"),
        geography=geo("england", ["England"]), eligible_applicant_types=["school", "community_group", "charity"],
        fsm_pp_deprivation={"deprivation": "unknown", "notes": "Prioritises organisations with smaller annual "
                                                               "incomes"},
        excluded_expenditure="For schools: curriculum-based activities or anything during the school day; "
                             "improvements to school buildings, outdoor areas or equipment; training for school "
                             "staff; school trips, after-school clubs, alternative learning environments",
        writing_restrictions=wr("unknown", "prohibited", "Funder does not accept applications written by private "
                                                         "businesses, consultants or bid writers"),
        other_criteria=crit("Project must mainly benefit and involve the communities around the school",
                            "At least 2 unrelated board or committee members", "Only one live grant at a time"),
        categories=["community"], workload="high", researcher_confidence="high"),
    opp("Nineveh Charitable Trust grants", "Nineveh Charitable Trust", "rolling", "https://www.ninevehtrust.org.uk/",
        _quote=None, funder_type="trust_foundation",
        award=award(notes="No set min/max. Recent school awards £2,000–£4,000 (PTA+); Grants4Schools suggests "
                          "about £5,000 a year at most"),
        dates=dates(notes="PTA+ reports about £120,000 awarded four times a year"), geography=geo("unknown"),
        eligible_applicant_types=["school"],
        eligible_expenditure="Environmental understanding: school farms, sensory gardens, forest school, tree "
                             "planting",
        categories=["environment", "outdoor_learning"], workload="moderate", researcher_confidence="low",
        notes="Secondary sources only"),
    opp("Community Tree Planting Fund", "The Tree Council and Network Rail", "unknown", "https://treecouncil.org.uk/",
        funder_type="national_charity", award=award(10000, 2500),
        dates=dates(notes="Reopened June 2026; current status not verified"), geography=geo("unknown"),
        eligible_applicant_types=["charity", "community_group", "school", "local_authority"],
        categories=["environment"], workload="moderate", researcher_confidence="low"),
    opp("Co-op Local Community Fund", "Co-op", "closed", "https://www.coop.co.uk/causes", funder_type="business",
        award=award(None, 500), dates=dates(None, "2026-06-24", False, "Next round expected around June 2027"),
        geography=geo("local", [], "Linked to local Co-op store communities"),
        eligible_applicant_types=["school", "church", "charity", "community_group"],
        other_criteria=crit("One applicant needs a Co-op membership number",
                            "Check a Co-op store community covers the school's village"),
        categories=["food", "wellbeing", "community"], workload="low", researcher_confidence="medium"),
    opp("Funding for Schools", "LoveReading4Kids", "rolling", "https://www.lovereading4kids.co.uk/",
        funder_type="business", award=award(5000, 1000, "in_kind", "Book credit"), dates=dates(rolling=True),
        geography=geo("unknown"), eligible_applicant_types=["school"],
        fsm_pp_deprivation={"deprivation": "priority", "notes": "Prioritises Free School Meal and Pupil Premium "
                                                                "levels and deprivation"},
        eligible_expenditure="Books for reading for pleasure (not textbooks)",
        other_criteria=crit("Application must come from the school, not the PTA"),
        categories=["reading"], workload="low", researcher_confidence="medium"),
    opp("Ford Britain Trust grants", "Ford Britain Trust", "closed", None,
        ev=[{"url": A_REF, "quote": "2026 deadlines 31 Oct and 30 Nov have passed", "accessed": D}],
        funder_type="trust_foundation", award=award(3000, notes="£250 small grants; up to £3,000 larger grants"),
        dates=dates(notes="2026 deadlines 31 Oct and 30 Nov have passed; next round autumn 2027"),
        geography=geo("uk", ["United Kingdom"], "Projects near Ford sites score higher"),
        eligible_expenditure="Reportedly includes school grounds and gardening equipment",
        categories=["equipment", "community"], researcher_confidence="low",
        notes="Identified from a Lancaster CVS bulletin; funder page not checked"),
    opp("Marsden Building Society Charitable Foundation", "Community Foundation for Lancashire", "closed",
        "https://www.lancsfoundation.org.uk/grants", funder_type="community_foundation", award=award(3000),
        dates=dates(None, "2026-05-06", False, "Next round expected spring 2027"),
        geography=geo("county", ["Lancashire"]),
        fsm_pp_deprivation={"deprivation": "unknown", "notes": "Priorities include the environment and reducing "
                                                               "isolation"},
        other_criteria=crit("Whether schools are eligible is unverified"), categories=["environment", "community"],
        researcher_confidence="medium"),
    opp("Fort Vale Foundation Fund", "Community Foundation for Lancashire", "unknown",
        "https://www.lancsfoundation.org.uk/grants", funder_type="community_foundation", award=award(4000),
        dates=dates(notes="Deadline TBC"),
        geography=geo("local", ["North East Lancashire"], "Supports local people and grassroots organisations in "
                                                          "N. E. Lancashire"),
        other_criteria=crit("Whether Ribble Valley and schools qualify is unverified"),
        categories=["community"], researcher_confidence="low"),
    opp("URC North Western Synod grants", "United Reformed Church North Western Synod", "closed", None,
        ev=[{"url": A_REF, "quote": "Grants go to churches for mission, building and youth work", "accessed": D}],
        funder_type="religious", award=award(notes="Discretionary; a secondary source says up to £50,000"),
        dates=dates(None, "2026-10-31"), geography=geo("region", ["North West"]),
        eligible_applicant_types=["church"], categories=["community"], researcher_confidence="medium",
        notes="School cannot apply directly; only through a URC congregation partner"),
    opp("SUEZ Communities Fund", "Grantscape", "open", None,
        ev=[{"url": A_REF, "quote": "from 7 May 2026 the SUEZ Communities Fund took over in eligible postcodes",
             "accessed": D}],
        funder_type="trust_foundation", dates=dates("2026-05-07", notes="Open in eligible postcodes"),
        geography=geo("local", [], "Eligible postcodes only; BB7 9AZ not checked"),
        categories=["environment", "community"], researcher_confidence="low",
        notes="Replaces the closed Lancashire Environmental Fund"),
    opp("Shared Prosperity & Jubilee Fund", "Ribble Valley Borough Council", "unknown", None,
        ev=[{"url": "https://ribblevalley.moderngov.co.uk/", "quote": None, "accessed": D}],
        funder_type="local_authority",
        award=award(notes="Pot of £1,650,810; capital awards e.g. West Bradford Village Hall playground £20,774"),
        dates=dates(notes="Last expression-of-interest window closed 5 Jan 2026; current status unknown"),
        geography=geo("local", ["Ribble Valley"]), eligible_applicant_types=["community_group", "other"],
        other_criteria=crit("School eligibility not verified — route via parish council or community group"),
        categories=["community", "grounds"], researcher_confidence="low"),
    opp("I Dig Trees", "TCV (The Conservation Volunteers)", "open", None,
        ev=[{"url": A_REF, "quote": "Listed as open (secondary source)", "accessed": D}],
        funder_type="national_charity", award=award(typ="in_kind", notes="Free tree packs"),
        geography=geo("unknown"), other_criteria=crit("Trees for publicly accessible land"),
        categories=["environment"], researcher_confidence="low"),
    opp("Sound Foundation instrument grants", "Universal Music UK Sound Foundation", "unknown", None,
        ev=[{"url": A_REF, "quote": "2025 deadline 25 June 2025", "accessed": D}], funder_type="trust_foundation",
        award=award(1000, typ="equipment", notes="Instruments (2025 information)"),
        dates=dates(notes="2025 deadline 25 June 2025; 2026/27 round not checked"), geography=geo("unknown"),
        categories=["music"], researcher_confidence="low", notes="Possibly out of date"),
    opp("Hope Beyond", "Benefact Trust (formerly Allchurches)", "unknown", None,
        ev=[{"url": A_REF, "quote": "Schools and other educational establishments", "accessed": D}],
        funder_type="religious", geography=geo("unknown"), eligible_applicant_types=["church", "charity"],
        excluded_expenditure="Schools and other educational establishments excluded",
        categories=["community"], researcher_confidence="medium"),
    opp("Outdoor Learning Leader grant", "Ernest Cook Trust", "unknown", "https://www.ernestcooktrust.org.uk/grants",
        _quote="Schools are not eligible", funder_type="trust_foundation",
        award=award(20000, notes="Up to £20,000 a year"), geography=geo("region", ["Cumbria", "Lancashire"]),
        eligible_applicant_types=["other"], categories=["outdoor_learning"], researcher_confidence="medium",
        notes="Schools are not eligible"),
    opp("Lancashire Environmental Fund", "Lancashire Environmental Fund", "closed", None,
        ev=[{"url": A_REF, "quote": "is now closed to applications", "accessed": D}], funder_type="trust_foundation",
        geography=geo("county", ["Lancashire"]), categories=["environment"], researcher_confidence="high",
        notes="Closed; SUEZ Communities Fund (Grantscape) took over from 7 May 2026"),
    opp("Tesco Stronger Starts", "Tesco", "discontinued", None,
        ev=[{"url": A_REF, "quote": "now points applicants to Tesco Fruit & Veg grants", "accessed": D}],
        funder_type="business", geography=geo("unknown"), categories=["food"], researcher_confidence="high",
        notes="Replaced for new applicants by Tesco Fruit & Veg grants"),
    opp("HARP Foundation", "Community Foundation for Lancashire", "unknown", "https://www.lancsfoundation.org.uk/grants",
        funder_type="community_foundation", geography=geo("local", ["Rossendale", "Bury"], "Haslingden or Bury"),
        categories=["community"], researcher_confidence="medium",
        notes="Listed as wrong geography for Barrow"),
]

# ------------------------------------------------------------------ Report B (7-page "School funding audit")
report_b = [
    opp("BlueSpark Foundation grants", "BlueSpark Foundation", "open", None,
        ev=[{"url": B_REF, "quote": "next review Feb 2027, anticipated payment ~1 Apr", "accessed": D}],
        funder_type="trust_foundation",
        award=award(5000, notes="Often below £2k; minimum not stated"),
        dates=dates(notes="Open form; next review Feb 2027; anticipated payment about 1 Apr; exact deadline "
                          "not stated"),
        geography=geo("england", ["England"]), eligible_applicant_types=["school"],
        match_funding={"required": "no", "notes": "No compulsory match; own contribution favourable, especially "
                                                  "over £2k"},
        eligible_expenditure="Additional small-scale experiences, equipment, arts or sport where the grant makes "
                             "a crucial contribution",
        writing_restrictions=wr(notes="Project leader must complete; AI policy unknown"),
        categories=["arts", "sport", "equipment", "stem"], workload="moderate", researcher_confidence="medium"),
    opp("Tesco Fruit & Veg Grants", "Tesco", "rolling", "https://www.tescoplc.com/fruit-and-veg-grants",
        funder_type="business", award=award(1500, 500, notes="Cash after shortlist and customer vote; "
                                                             "£500/£1,000/£1,500"),
        dates=dates(rolling=True, notes="Open rolling; voting every four months"),
        geography=geo("uk", ["United Kingdom"]), eligible_applicant_types=["school", "charity", "community_group"],
        match_funding={"required": "no", "notes": None},
        eligible_expenditure="Healthy snacks, fruit/veg growing, food clubs",
        excluded_expenditure="Retrospective costs, statutory duties, overheads, political/religious promotion",
        categories=["food", "wellbeing"], workload="low", researcher_confidence="high"),
    opp("Local School Nature Grants", "Learning through Landscapes", "upcoming", "https://www.ltl.org.uk/",
        funder_type="national_charity",
        award=award(500, typ="mixed", notes="£500 catalogue goods + £150 kit + survey + staff training; no cash or "
                                            "top-up"),
        dates=dates("2027-01-11", "2027-04-02", False, "Decision 16 Apr 2027"),
        geography=geo("region", ["England", "Scotland", "Wales"]), eligible_applicant_types=["school"],
        other_criteria=crit("Only if the school has never been awarded this grant", "Staff training is required"),
        categories=["outdoor_learning", "environment", "cpd"], workload="low", researcher_confidence="high"),
    opp("Holiday Grants", "Henry Smith Charity", "open", "https://www.henrysmithcharity.org.uk/",
        funder_type="trust_foundation", award=award(3150, 500),
        dates=dates("2026-12-01", "2027-03-18", False, "For trips 12 Jan–30 Apr 2027; apply at least 6 weeks "
                                                       "before the trip; may close early. Later windows: 19 Mar–19 "
                                                       "Aug, 20 Aug–19 Nov"),
        geography=geo("uk", ["United Kingdom"]), eligible_applicant_types=["school"],
        fsm_pp_deprivation={"deprivation": "priority", "notes": "Children 13 and under facing hardship or "
                                                                "disability; area deprivation priority but "
                                                                "evidence of beneficiary need may qualify"},
        excluded_expenditure="Curricular or religious trips, family or overseas trips, expensive theme parks",
        writing_restrictions=wr("applicant_must_write", "unknown", "AI may help with structure only; the "
                                                                   "applicant writes"),
        categories=["trips", "disadvantaged", "send"], workload="moderate", researcher_confidence="medium"),
    opp("Ford Britain Trust grants", "Ford Britain Trust", "open", None,
        ev=[{"url": B_REF, "quote": "Large up to £4,000, 1 Nov-31 Dec; small up to £500", "accessed": D}],
        funder_type="trust_foundation",
        award=award(4000, notes="Large up to £4,000 (1 Nov–31 Dec); small up to £500 (Mar–Apr and Sep–Oct); "
                                "minimum unpublished"),
        dates=dates("2026-11-01", "2026-12-31", False, "Large-grant window"),
        geography=geo("uk", ["United Kingdom"], "Geographical priority for Ford areas, not guaranteed"),
        eligible_applicant_types=["school", "pta"],
        excluded_expenditure="Major works, travel, religion, research, third-party fundraising (old PDF)",
        categories=["equipment", "community"], workload="moderate", researcher_confidence="low",
        conflicts_noted="Old PDF has conflicting windows; confirm before applying"),
    opp("Local Member Grants", "Lancashire County Council", "rolling", None,
        ev=[{"url": B_REF, "quote": "PTA/friends association with constitution and own account", "accessed": D}],
        funder_type="local_authority", award=award(2000, 100),
        dates=dates(rolling=True, notes="Live scheme; depends on councillor's remaining budget; no fixed closing "
                                        "date verified"),
        geography=geo("county", ["Lancashire"]), eligible_applicant_types=["pta", "community_group"],
        excluded_expenditure="Salaries, recurring core costs, retrospective costs, religious/political projects",
        other_criteria=crit("PTA needs a constitution and its own bank account; school itself excluded"),
        categories=["community", "equipment", "trips"], workload="low", researcher_confidence="medium"),
    opp("Outdoor Essentials", "Ernest Cook Trust", "upcoming", "https://www.ernestcooktrust.org.uk/grants",
        funder_type="trust_foundation", award=award(500, 500, notes="Fixed £500 for primary"),
        dates=dates(notes="UK-wide round anticipated Jan 2027; no exact dates"),
        geography=geo("uk", ["United Kingdom"]), eligible_phases=["primary"], eligible_applicant_types=["school"],
        fsm_pp_deprivation={"deprivation": "priority", "notes": "Deprivation priority"},
        eligible_expenditure="Outdoors transport, clothing, grounds, training",
        categories=["outdoor_learning", "equipment"], workload="low", researcher_confidence="medium"),
    opp("Free trees", "Woodland Trust", "open",
        "https://www.woodlandtrust.org.uk/plant-trees/schools-and-communities/", funder_type="national_charity",
        award=award(typ="in_kind", notes="Up to 420 trees (packs 15+); guards not supplied; check stock"),
        dates=dates(notes="Applications advertised for March 2027 delivery; expected to close in January"),
        geography=geo("gb", ["Great Britain"]), eligible_applicant_types=["school", "community_group"],
        other_criteria=crit("Suitable site and landowner permission"),
        categories=["environment", "outdoor_learning"], workload="low", researcher_confidence="high"),
    opp("Movement Fund", "Sport England", "rolling", None,
        ev=[{"url": B_REF, "quote": "£300-£15,000 grants or crowdfunding pledges, rolling", "accessed": D}],
        funder_type="government", award=award(15000, 300, notes="Grants or crowdfunding pledges"),
        dates=dates(rolling=True, notes="Apply 12 weeks before start"), geography=geo("england", ["England"]),
        eligible_applicant_types=["school", "community_group"],
        writing_restrictions=wr("permitted", "unknown", "AI accepted subject to accuracy"),
        other_criteria=crit("Genuine wider community activity, not normal school provision",
                            "Governance: 3 unrelated committee members", "Pledge may require crowdfunding"),
        categories=["sport", "community"], workload="high", researcher_confidence="medium"),
    opp("National Lottery Awards for All England", "National Lottery Community Fund", "rolling",
        "https://www.tnlcommunityfund.org.uk/funding/funding-programmes/national-lottery-awards-for-all-england",
        funder_type="lottery", award=award(20000, 300), dates=dates(rolling=True, notes="Projects up to 2 years"),
        geography=geo("england", ["England"]), eligible_applicant_types=["school", "community_group"],
        excluded_expenditure="School-specific exclusions: curriculum, school day, school grounds/building/"
                             "equipment, school trips/clubs, staff training",
        writing_restrictions=wr("permitted", "prohibited", "Own bid only; AI permitted; no commercial bid writers"),
        other_criteria=crit("Main beneficiaries must be the wider community"),
        categories=["community"], workload="high", researcher_confidence="high"),
    opp("Connecting Communities", "Morrisons Foundation", "rolling", None,
        ev=[{"url": B_REF, "quote": "rolling up to £20k capital, fully funded", "accessed": D}],
        funder_type="business", award=award(20000, notes="Capital, fully funded"), dates=dates(rolling=True),
        geography=geo("unknown"), eligible_applicant_types=["pta", "charity"],
        other_criteria=crit("Charity-registered PTA with filed accounts",
                            "Property ownership or lease of at least 3 years; community facility",
                            "No exempt charities or religious/political message",
                            "Recent-award (two-year) rule conflict — confirm"),
        categories=["community", "grounds"], workload="high", researcher_confidence="medium"),
    opp("HARP Foundation", "Community Foundation for Lancashire", "open", "https://www.lancsfoundation.org.uk/grants",
        funder_type="community_foundation", award=award(3000),
        dates=dates("2026-12-03", "2027-01-08", False),
        geography=geo("radius", [], "Within 10 miles of live HARP sites in Bury or Haslingden"),
        eligible_applicant_types=["community_group", "church", "charity"],
        other_criteria=crit("Within 10 miles of a live HARP site — check exact radius",
                            "School not listed as an eligible applicant; check PTA status"),
        categories=["community"], researcher_confidence="medium"),
    opp("Fort Vale Foundation", "Community Foundation for Lancashire", "unknown",
        "https://www.lancsfoundation.org.uk/grants", funder_type="community_foundation", award=award(4000),
        dates=dates(notes="Opening/closing TBC"), geography=geo("local", ["Ribble Valley"], "Ribble Valley included"),
        eligible_applicant_types=["charity", "community_group"],
        excluded_expenditure="Statutory provision; religious promotion",
        other_criteria=crit("Suitable constituted charitable partner with 3 unrelated trustees; must be principal "
                            "funder"),
        categories=["stem", "sport", "environment"], researcher_confidence="medium"),
    opp("Recreation & Culture grants", "Ribble Valley Borough Council", "open", None,
        ev=[{"url": B_REF, "quote": "Open to 9am 11 Jan 2027; schools/faith groups excluded", "accessed": D}],
        funder_type="local_authority", dates=dates(None, "2027-01-11", False, "Closes 9am"),
        geography=geo("local", ["Ribble Valley"]), eligible_applicant_types=["community_group"],
        match_funding={"required": "yes", "notes": "At least 50% match normally"},
        other_criteria=crit("Schools and faith groups excluded; a separate non-profit may qualify for a genuine "
                            "community project"),
        categories=["sport", "arts", "community"], researcher_confidence="medium"),
    opp("Voluntary Organisation grants", "Ribble Valley Borough Council", "closed", None,
        ev=[{"url": B_REF, "quote": "Specific page says closed 1 Feb 2026, listings conflict", "accessed": D}],
        funder_type="local_authority", dates=dates(None, "2026-02-01", notes="No 2027 round validated"),
        geography=geo("local", ["Ribble Valley"]), eligible_applicant_types=["community_group"],
        categories=["community"], researcher_confidence="low"),
    opp("Partnership Grants", "Royal Society", "closed", "https://royalsociety.org/grants/partnership-grants/",
        funder_type="national_charity", award=award(3000, notes="STEM investigation"),
        dates=dates("2026-02-23", "2026-12-01", False, "Monitor 2027 round"),
        geography=geo("uk", ["United Kingdom"]), eligible_phases=["primary", "secondary", "all_through", "special"],
        eligible_applicant_types=["school"], other_criteria=crit("Must partner with a STEM professional"),
        categories=["stem"], researcher_confidence="medium"),
    opp("Primary Science Teaching Empowerment Fund", "Royal Society of Chemistry", "closed", None,
        ev=[{"url": B_REF, "quote": "latest 6 Mar 2026 closed; no 2027 date", "accessed": D}],
        funder_type="national_charity", award=award(600, notes="Teacher-led collaborative CPD with other schools"),
        dates=dates(None, "2026-03-06"), geography=geo("uk", ["United Kingdom"]), eligible_phases=["primary"],
        eligible_applicant_types=["school"],
        writing_restrictions=wr("applicant_must_write", "unknown", "Responsible AI use limited to presentation "
                                                                   "per RSC policy"),
        categories=["stem", "cpd"], researcher_confidence="medium"),
    opp("Book bursaries", "Siobhan Dowd Trust", "rolling", None,
        ev=[{"url": B_REF, "quote": "Rolling monthly bookshop selection", "accessed": D}],
        funder_type="trust_foundation",
        award=award(typ="in_kind", notes="£2k is the total monthly programme, not a school award; individual "
                                         "amount unknown"),
        dates=dates(rolling=True), geography=geo("unknown"), eligible_applicant_types=["school"],
        categories=["reading", "disadvantaged"], researcher_confidence="low"),
    opp("Libraries for Primaries", "Libraries for Primaries", "open", None,
        ev=[{"url": B_REF, "quote": "2026/27 EOI", "accessed": D}], funder_type="national_charity",
        award=award(typ="in_kind", notes="Books, furniture, training; individual value and selection threshold "
                                         "unconfirmed"),
        dates=dates(notes="2026/27 expression of interest"), geography=geo("unknown"), eligible_phases=["primary"],
        eligible_applicant_types=["school"], categories=["reading"], researcher_confidence="low"),
    opp("School trip subsidies", "Field Studies Council", "unknown", None,
        ev=[{"url": B_REF, "quote": "up to 100% if PP >=50% or postcode IMD 1-3", "accessed": D}],
        funder_type="national_charity",
        award=award(typ="mixed", notes="Contribution based on PP %; up to 100% if PP ≥50% or postcode IMD 1–3"),
        geography=geo("unknown"), eligible_applicant_types=["school"],
        fsm_pp_deprivation={"deprivation": "priority", "notes": "Subsidy level depends on PP % / IMD"},
        categories=["trips", "outdoor_learning", "disadvantaged"], researcher_confidence="low"),
    opp("Community Programme", "Wickes", "open", None,
        ev=[{"url": B_REF, "quote": "GB schools eligible for donated products", "accessed": D}],
        funder_type="business", award=award(typ="equipment", notes="Donated products; store-dependent value"),
        geography=geo("gb", ["Great Britain"]), eligible_applicant_types=["school"],
        categories=["grounds", "equipment"], researcher_confidence="low"),
    opp("Holiday Club grants", "United Reformed Church", "unknown", None,
        ev=[{"url": B_REF, "quote": "£50 or £100 for URC churches to run holiday clubs", "accessed": D}],
        funder_type="religious", award=award(100, 50), geography=geo("unknown"),
        eligible_applicant_types=["church"], categories=["community"], researcher_confidence="low"),
    opp("Breakfast club support", "Magic Breakfast", "unknown", None,
        ev=[{"url": B_REF, "quote": "England 35% PP threshold", "accessed": D}], funder_type="national_charity",
        award=award(250, typ="mixed", notes="£250 start-up plus food support"),
        geography=geo("england", ["England"]), eligible_applicant_types=["school"],
        fsm_pp_deprivation={"pp_min_percent": 35, "deprivation": "required", "notes": "35% PP threshold"},
        categories=["food", "disadvantaged"], researcher_confidence="medium"),
    opp("theatre works!", "theatre works!", "upcoming", None,
        ev=[{"url": B_REF, "quote": "11 Jan-19 Feb 2027, minimum 40% PP/FSM", "accessed": D}],
        funder_type="national_charity", award=award(typ="in_kind", notes="Theatre tickets, transport and "
                                                                         "educational activities"),
        dates=dates("2027-01-11", "2027-02-19"), geography=geo("unknown"), eligible_applicant_types=["school"],
        fsm_pp_deprivation={"pp_min_percent": 40, "deprivation": "required", "notes": "Minimum 40% PP/FSM"},
        categories=["arts", "trips"], researcher_confidence="medium"),
    opp("Restore the Music — Primary", "Restore the Music", "upcoming", None,
        ev=[{"url": B_REF, "quote": "Primary up to £10k, EOI 10 Feb 2027", "accessed": D}],
        funder_type="national_charity", award=award(10000, typ="equipment"),
        dates=dates(None, "2027-02-10", notes="Expression of interest deadline"),
        geography=geo("local", ["London", "Birmingham", "Manchester", "Newcastle"],
                      "Current focus cities; above-average FSM/PP"),
        eligible_phases=["primary"], eligible_applicant_types=["school"],
        fsm_pp_deprivation={"deprivation": "required", "notes": "Above-average FSM/PP"},
        categories=["music"], researcher_confidence="medium"),
    opp("Grants", "True Colours Trust", "rolling", None,
        ev=[{"url": B_REF, "quote": "Up to £10k rolling disability/life-limiting condition projects", "accessed": D}],
        funder_type="trust_foundation", award=award(10000), dates=dates(rolling=True), geography=geo("unknown"),
        eligible_applicant_types=["charity"],
        other_criteria=crit("Specialist non-profit eligibility not established for a mainstream school"),
        categories=["send"], researcher_confidence="low"),
]


def doc(label, opps, gaps, not_checked):
    return {
        "schema_version": "1.0", "agent": None, "research_date": D,
        "research_scope": {"categories": [], "areas": ["England", "Lancashire", "Ribble Valley"],
                           "notes": f"{label}. Test school: Barrow URC Primary School (URN 119397)."},
        "sources_consulted": [], "opportunities": opps,
        "coverage_notes": {"gaps": gaps, "not_checked": not_checked},
    }


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    (OUT / "report_a_funding_report.json").write_text(json.dumps(doc(
        "Initial report A (15-page Funding Report)", report_a,
        ["Second research pass needed on supermarket, utility, Rotary/Lions, Sport England and LCC/RVBC funds"],
        ["Asda Foundation", "Aldi", "Sainsbury's", "Morrisons Foundation", "Lidl", "Sport England",
         "Clitheroe and Whalley Rotary/Lions", "United Utilities", "Electricity North West", "housing associations",
         "Methodist and Diocese of Blackburn funds", "Lancashire County Council community grants",
         "Ribble Valley BC culture and sports grants", "DfE breakfast-club funding"]),
        indent=1, ensure_ascii=False), encoding="utf-8")
    (OUT / "report_b_funding_audit.json").write_text(json.dumps(doc(
        "Initial report B (7-page School funding audit)", report_b,
        ["Computing-specific capital, staff development, mental health/SEND, local firms, Clitheroe "
         "Rotary/Lions, local church partnerships"],
        ["Asda Foundation (no suitable live round validated)"]), indent=1, ensure_ascii=False), encoding="utf-8")
    print(len(report_a), len(report_b))
