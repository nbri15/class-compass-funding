from datetime import date, timedelta
from decimal import Decimal

from app.extensions import db
from app.matching import evaluate
from app.models import GeographicArea, School
from tests.factories import make_opp


def barrow():
    return School.query.filter_by(urn="119397").first()


def test_barrow_profile_resolves_to_ribble_valley(app):
    s = barrow()
    assert s.area.name == "Ribble Valley"
    assert "Lancashire" in [a.name for a in s.area.lineage()]


def test_lancashire_only_grant_not_recommended_outside_lancashire(app):
    o = make_opp("Lancs only", areas=("Lancashire",))
    other = School(name="Leeds Primary", phase="primary", provenance={},
                   area=GeographicArea.query.filter_by(name="Yorkshire and the Humber").first())
    db.session.add(other)
    assert evaluate(other, o).classification() == "ineligible"
    assert evaluate(barrow(), o).classification() != "ineligible"


def test_fsm_threshold_is_hard_rule(app):
    o = make_opp("High FSM", fsm_min=Decimal("35"))
    r = evaluate(barrow(), o)  # Barrow 5.8% FSM
    assert r.classification() == "ineligible"
    assert any("35" in b for b in r.blockers)


def test_pp_threshold_is_hard_rule(app):
    o = make_opp("Magic Breakfast style", pp_min=Decimal("35"))
    assert evaluate(barrow(), o).classification() == "ineligible"


def test_expired_opportunity_not_available(app):
    o = make_opp("Expired", closing=date.today() - timedelta(days=1))
    r = evaluate(barrow(), o)
    assert r.classification() == "ineligible"
    assert "Closed" in r.blockers[0]


def test_pta_only_grant_never_directly_available(app):
    o = make_opp("PTA only", applicants=("pta",))
    s = barrow()
    s.has_pta = None
    assert evaluate(s, o).classification() == "further_info"
    s.has_pta = True
    r = evaluate(s, o)
    assert r.classification() == "potential"
    assert any("PTA" in c for c in r.cautions)
    assert not any("can apply directly" in x for x in r.reasons)
    s.has_pta = False
    assert evaluate(s, o).classification() == "ineligible"


def test_missing_information_triggers_check_not_approval(app):
    o = make_opp("Unknown phases", phases=None)
    assert evaluate(barrow(), o).classification() == "further_info"
    o2 = make_opp("No geography", areas=())
    assert evaluate(barrow(), o2).classification() == "further_info"
    s = barrow()
    s.fsm_percent = None
    o3 = make_opp("Needs FSM", fsm_min=Decimal("10"))
    assert evaluate(s, o3).classification() == "further_info"


def test_strong_match_when_everything_known_and_verified(app):
    o = make_opp("Perfect", areas=("Lancashire",))
    r = evaluate(barrow(), o)
    assert r.classification() == "strong", r.as_dict()


def test_unverified_record_never_strong(app):
    o = make_opp("Unverified", verified=False)
    assert evaluate(barrow(), o).classification() == "potential"


def test_upcoming(app):
    o = make_opp("Soon", status="upcoming", opening=date.today() + timedelta(days=10),
                 closing=date.today() + timedelta(days=60))
    assert evaluate(barrow(), o).classification() == "upcoming"


def test_church_only_grant_ineligible_for_school(app):
    o = make_opp("Synod", applicants=("church",))
    assert evaluate(barrow(), o).classification() == "ineligible"


def test_deprivation_priority_is_caution_not_exclusion(app):
    o = make_opp("Deprivation weighted", deprivation="priority")
    r = evaluate(barrow(), o)
    assert r.classification() == "potential"
