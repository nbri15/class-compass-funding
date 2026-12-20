from datetime import date, timedelta

from app.extensions import db
from app.models import Funder, FundingOpportunity, GeographicArea, OpportunityGeography


def make_opp(name="Test Grant", areas=("England",), status="open", closing=None, opening=None,
             applicants=("school",), phases=("primary",), fsm_min=None, pp_min=None, verified=True,
             published=False, deprivation="none", **kw):
    f = Funder(name=f"{name} Funder")
    o = FundingOpportunity(name=name, funder=f, status=status,
                           closing_date=closing if closing is not None else date.today() + timedelta(days=30),
                           opening_date=opening, eligible_applicant_types=list(applicants) if applicants is not None else None,
                           eligible_phases=list(phases) if phases is not None else None,
                           fsm_min_percent=fsm_min, pp_min_percent=pp_min, deprivation=deprivation,
                           verification_status="verified" if verified else "unverified",
                           publication_status="published" if published else "draft",
                           source_url="https://example.org/grant", max_award=1000, award_type="cash", **kw)
    for a in areas:
        o.geo_rules.append(OpportunityGeography(area=GeographicArea.query.filter_by(name=a).first(), rule="include"))
    db.session.add(o)
    db.session.flush()
    return o
