"""Database models.

Design rules:
- None / NULL means UNKNOWN. Unknown eligibility is never treated as satisfied.
- Nothing imported is published automatically: imports land in staging (ImportedRecord)
  and opportunities start as draft + unverified.
- No pupil-level data is stored anywhere. Schools hold school-level facts only.
"""
from datetime import date, datetime, timezone

from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


class TimestampMixin:
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    updated_at = db.Column(db.DateTime, default=utcnow, onupdate=utcnow, nullable=False)


# ---------------------------------------------------------------- accounts

class Trust(TimestampMixin, db.Model):
    """Multi-academy trust (for MAT accounts)."""
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(255), nullable=False)
    companies_house_number = db.Column(db.String(20))
    schools = db.relationship("School", back_populates="trust")


class User(UserMixin, TimestampMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    email = db.Column(db.String(255), unique=True, nullable=False, index=True)
    name = db.Column(db.String(255))
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="school")  # admin | school
    school_id = db.Column(db.Integer, db.ForeignKey("school.id"))
    trust_id = db.Column(db.Integer, db.ForeignKey("trust.id"))
    is_active_account = db.Column(db.Boolean, default=True, nullable=False)
    last_login_at = db.Column(db.DateTime)
    failed_logins = db.Column(db.Integer, default=0, nullable=False)
    locked_until = db.Column(db.DateTime)

    school = db.relationship("School", foreign_keys=[school_id])

    def set_password(self, pw: str):
        if len(pw) < 10:
            raise ValueError("Password must be at least 10 characters.")
        self.password_hash = generate_password_hash(pw)

    def check_password(self, pw: str) -> bool:
        return check_password_hash(self.password_hash, pw)

    @property
    def is_admin(self):
        return self.role == "admin"

    @property
    def is_active(self):
        return self.is_active_account


# ---------------------------------------------------------------- reference data

opportunity_categories = db.Table(
    "opportunity_category",
    db.Column("opportunity_id", db.Integer, db.ForeignKey("funding_opportunity.id"), primary_key=True),
    db.Column("category_id", db.Integer, db.ForeignKey("funding_category.id"), primary_key=True),
)

agent_categories = db.Table(
    "agent_category",
    db.Column("agent_id", db.Integer, db.ForeignKey("research_agent.id"), primary_key=True),
    db.Column("category_id", db.Integer, db.ForeignKey("funding_category.id"), primary_key=True),
)


class FundingCategory(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    slug = db.Column(db.String(50), unique=True, nullable=False)
    name = db.Column(db.String(120), nullable=False)


class GeographicArea(db.Model):
    """Hierarchy: UK > nation > region > county > district/LA > ward/parish. Expandable UK-wide."""
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(160), nullable=False)
    area_type = db.Column(db.String(30), nullable=False)  # country|nation|region|county|district|ward|other
    code = db.Column(db.String(20))  # e.g. ONS / LA code
    parent_id = db.Column(db.Integer, db.ForeignKey("geographic_area.id"))
    coverage_priority = db.Column(db.Boolean, default=False)  # show in coverage matrix
    parent = db.relationship("GeographicArea", remote_side=[id], backref="children")

    def lineage(self):
        node, out = self, []
        while node is not None:
            out.append(node)
            node = node.parent
        return out  # self first, root last

    def lineage_ids(self):
        return {a.id for a in self.lineage()}


class Funder(TimestampMixin, db.Model):
    """Grant provider."""
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(255), nullable=False, index=True)
    funder_type = db.Column(db.String(40), default="unknown")
    website = db.Column(db.String(500))
    notes = db.Column(db.Text)
    opportunities = db.relationship("FundingOpportunity", back_populates="funder")


# ---------------------------------------------------------------- funding opportunities

class FundingOpportunity(TimestampMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(255), nullable=False, index=True)
    funder_id = db.Column(db.Integer, db.ForeignKey("funder.id"), nullable=False)
    description = db.Column(db.Text)

    # Historical rounds: opportunities sharing programme_key are rounds of one programme.
    programme_key = db.Column(db.String(255), index=True)
    round_label = db.Column(db.String(120))
    superseded_by_id = db.Column(db.Integer, db.ForeignKey("funding_opportunity.id"))

    min_award = db.Column(db.Numeric(12, 2))
    max_award = db.Column(db.Numeric(12, 2))
    award_type = db.Column(db.String(20), default="unknown")
    award_notes = db.Column(db.Text)

    opening_date = db.Column(db.Date)
    closing_date = db.Column(db.Date)
    is_rolling = db.Column(db.Boolean)  # None = unknown
    date_notes = db.Column(db.Text)
    status = db.Column(db.String(20), default="unknown", nullable=False)

    geographic_scope = db.Column(db.String(20), default="unknown")
    geographic_notes = db.Column(db.Text)

    eligible_phases = db.Column(db.JSON)          # None = unknown
    eligible_school_types = db.Column(db.JSON)    # None = unknown
    eligible_applicant_types = db.Column(db.JSON)  # None = unknown

    fsm_min_percent = db.Column(db.Numeric(5, 2))
    pp_min_percent = db.Column(db.Numeric(5, 2))
    deprivation = db.Column(db.String(20), default="unknown")
    deprivation_notes = db.Column(db.Text)

    match_funding_required = db.Column(db.String(10), default="unknown")
    match_funding_notes = db.Column(db.Text)
    eligible_expenditure = db.Column(db.Text)
    excluded_expenditure = db.Column(db.Text)

    ai_drafting_policy = db.Column(db.String(30), default="unknown")
    third_party_writing_policy = db.Column(db.String(20), default="unknown")
    writing_policy_notes = db.Column(db.Text)

    source_url = db.Column(db.String(1000))
    application_url = db.Column(db.String(1000))
    evidence = db.Column(db.JSON)  # list of {url, quote, accessed}
    last_checked_at = db.Column(db.DateTime)

    verification_status = db.Column(db.String(20), default="unverified", nullable=False)
    publication_status = db.Column(db.String(20), default="draft", nullable=False)
    needs_reverification = db.Column(db.Boolean, default=False, nullable=False)
    workload = db.Column(db.String(20))  # low | moderate | high (staff workload, not likelihood)

    discovered_by_agent_id = db.Column(db.Integer, db.ForeignKey("research_agent.id"))
    origin_batch_id = db.Column(db.Integer, db.ForeignKey("import_batch.id"))

    funder = db.relationship("Funder", back_populates="opportunities", lazy="joined")
    categories = db.relationship("FundingCategory", secondary=opportunity_categories, lazy="selectin")
    geo_rules = db.relationship("OpportunityGeography", cascade="all, delete-orphan", back_populates="opportunity",
                                lazy="selectin")
    criteria = db.relationship("EligibilityCriterion", cascade="all, delete-orphan", back_populates="opportunity",
                               lazy="selectin")
    verifications = db.relationship("VerificationRecord", cascade="all, delete-orphan", back_populates="opportunity",
                                    order_by="VerificationRecord.created_at.desc()", lazy="selectin")
    conflicts = db.relationship("FieldConflict", cascade="all, delete-orphan", back_populates="opportunity",
                                lazy="selectin")
    discovered_by = db.relationship("ResearchAgent")

    @property
    def open_conflicts(self):
        return [c for c in self.conflicts if c.status == "open"]

    @property
    def checked_by(self):
        """Who last confirmed this grant: 'AI', 'a person' or None."""
        v = next((v for v in self.verifications if v.accepted and v.outcome == "confirmed"), None)
        return None if v is None else ("a person" if v.user_id else "AI")

    def is_expired(self, today: date | None = None):
        today = today or date.today()
        return self.closing_date is not None and self.closing_date < today


class OpportunityGeography(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    opportunity_id = db.Column(db.Integer, db.ForeignKey("funding_opportunity.id"), nullable=False)
    area_id = db.Column(db.Integer, db.ForeignKey("geographic_area.id"), nullable=False)
    rule = db.Column(db.String(10), nullable=False, default="include")  # include | exclude | priority
    opportunity = db.relationship("FundingOpportunity", back_populates="geo_rules")
    area = db.relationship("GeographicArea", lazy="joined")


class EligibilityCriterion(db.Model):
    """Extra criteria not covered by structured fields, e.g. '3 unrelated trustees', '3-mile radius'."""
    id = db.Column(db.Integer, primary_key=True)
    opportunity_id = db.Column(db.Integer, db.ForeignKey("funding_opportunity.id"), nullable=False)
    description = db.Column(db.Text, nullable=False)
    requires_confirmation = db.Column(db.Boolean, default=True, nullable=False)
    opportunity = db.relationship("FundingOpportunity", back_populates="criteria")


class FieldConflict(TimestampMixin, db.Model):
    """Conflicting values from different sources, preserved for human review."""
    id = db.Column(db.Integer, primary_key=True)
    opportunity_id = db.Column(db.Integer, db.ForeignKey("funding_opportunity.id"), nullable=False)
    field_name = db.Column(db.String(80), nullable=False)
    current_value = db.Column(db.Text)
    current_source = db.Column(db.String(255))
    other_value = db.Column(db.Text)
    other_source = db.Column(db.String(255))
    status = db.Column(db.String(20), default="open", nullable=False)  # open | resolved
    resolution_note = db.Column(db.Text)
    opportunity = db.relationship("FundingOpportunity", back_populates="conflicts")


class VerificationRecord(TimestampMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    opportunity_id = db.Column(db.Integer, db.ForeignKey("funding_opportunity.id"), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    agent_id = db.Column(db.Integer, db.ForeignKey("research_agent.id"))
    method = db.Column(db.String(30), default="manual_check")  # manual_check | agent_import | source_monitor
    outcome = db.Column(db.String(20), nullable=False)  # confirmed | discrepancy | expired | not_found | proposed
    accepted = db.Column(db.Boolean, default=True, nullable=False)  # agent proposals start False
    fields_checked = db.Column(db.JSON)
    notes = db.Column(db.Text)
    evidence_url = db.Column(db.String(1000))
    evidence_excerpt = db.Column(db.Text)
    opportunity = db.relationship("FundingOpportunity", back_populates="verifications")
    user = db.relationship("User")
    agent = db.relationship("ResearchAgent")


# ---------------------------------------------------------------- research

class ResearchAgent(TimestampMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(40), unique=True, nullable=False)
    name = db.Column(db.String(120), nullable=False)
    description = db.Column(db.Text)
    prompt_template = db.Column(db.Text, nullable=False)
    provider = db.Column(db.String(20), default="manual", nullable=False)
    model = db.Column(db.String(120))  # never hardcoded; configurable per agent
    provider_config = db.Column(db.JSON)  # e.g. {"endpoint": "http://localhost:11434"}
    schedule_cron = db.Column(db.String(60))  # informational; run by external scheduler
    schedule_interval_days = db.Column(db.Integer)  # simple interval used by `flask schedule-research`
    enabled = db.Column(db.Boolean, default=True, nullable=False)
    monthly_spend_limit_gbp = db.Column(db.Numeric(8, 2), default=0)
    categories = db.relationship("FundingCategory", secondary=agent_categories)


class ResearchSource(TimestampMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(255), nullable=False)
    url = db.Column(db.String(1000), nullable=False)
    source_type = db.Column(db.String(30), default="funder_page")  # funder_page|rss|api|newsletter|cvs_bulletin|aggregator
    funder_id = db.Column(db.Integer, db.ForeignKey("funder.id"))
    opportunity_id = db.Column(db.Integer, db.ForeignKey("funding_opportunity.id"))
    area_id = db.Column(db.Integer, db.ForeignKey("geographic_area.id"))
    category_id = db.Column(db.Integer, db.ForeignKey("funding_category.id"))
    approved = db.Column(db.Boolean, default=False, nullable=False)  # only approved sources are monitored
    monitor_enabled = db.Column(db.Boolean, default=False, nullable=False)
    check_interval_hours = db.Column(db.Integer, default=24, nullable=False)
    terms_notes = db.Column(db.Text)
    last_hash = db.Column(db.String(64))
    last_checked_at = db.Column(db.DateTime)
    last_changed_at = db.Column(db.DateTime)
    last_status = db.Column(db.String(60))
    consecutive_failures = db.Column(db.Integer, default=0, nullable=False)
    funder = db.relationship("Funder")
    opportunity = db.relationship("FundingOpportunity")
    area = db.relationship("GeographicArea")
    category = db.relationship("FundingCategory")


class SourceSnapshot(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    source_id = db.Column(db.Integer, db.ForeignKey("research_source.id"), nullable=False, index=True)
    fetched_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    http_status = db.Column(db.Integer)
    content_hash = db.Column(db.String(64))
    text_content = db.Column(db.Text)  # normalised visible text, capped
    changed = db.Column(db.Boolean, default=False, nullable=False)
    reviewed = db.Column(db.Boolean, default=False, nullable=False)
    source = db.relationship("ResearchSource", backref=db.backref("snapshots", lazy="dynamic"))


class ResearchTask(TimestampMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    agent_id = db.Column(db.Integer, db.ForeignKey("research_agent.id"), nullable=False)
    title = db.Column(db.String(255), nullable=False)
    instructions = db.Column(db.Text)
    category_id = db.Column(db.Integer, db.ForeignKey("funding_category.id"))
    area_id = db.Column(db.Integer, db.ForeignKey("geographic_area.id"))
    status = db.Column(db.String(20), default="queued", nullable=False)
    # queued | running | awaiting_import | completed | failed | cancelled
    priority = db.Column(db.Integer, default=5, nullable=False)
    created_by = db.Column(db.String(60))  # "user:3", "agent:coverage"
    attempts = db.Column(db.Integer, default=0, nullable=False)
    max_attempts = db.Column(db.Integer, default=3, nullable=False)
    next_attempt_at = db.Column(db.DateTime)
    last_error = db.Column(db.Text)
    started_at = db.Column(db.DateTime)
    finished_at = db.Column(db.DateTime)
    dedupe_key = db.Column(db.String(255), index=True)
    result_batch_id = db.Column(db.Integer, db.ForeignKey("import_batch.id", use_alter=True, name="fk_task_result_batch"))
    alert_acknowledged = db.Column(db.Boolean, default=False, nullable=False)
    agent = db.relationship("ResearchAgent")
    category = db.relationship("FundingCategory")
    area = db.relationship("GeographicArea")


class ResearchLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    task_id = db.Column(db.Integer, db.ForeignKey("research_task.id"))
    source_id = db.Column(db.Integer, db.ForeignKey("research_source.id"))
    level = db.Column(db.String(10), default="info")
    message = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)


class ProviderUsage(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    provider = db.Column(db.String(20), nullable=False)
    model = db.Column(db.String(120))
    agent_id = db.Column(db.Integer, db.ForeignKey("research_agent.id"))
    task_id = db.Column(db.Integer, db.ForeignKey("research_task.id"))
    input_tokens = db.Column(db.Integer, default=0)
    output_tokens = db.Column(db.Integer, default=0)
    cost_gbp = db.Column(db.Numeric(10, 4), default=0)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False)


class ImportBatch(TimestampMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    label = db.Column(db.String(255), nullable=False)
    input_type = db.Column(db.String(10), nullable=False)  # json | csv | pdf | paste
    filename = db.Column(db.String(255))
    agent_id = db.Column(db.Integer, db.ForeignKey("research_agent.id"))
    task_id = db.Column(db.Integer, db.ForeignKey("research_task.id"))
    research_date = db.Column(db.Date)
    raw_content = db.Column(db.Text)       # untrusted text, displayed escaped only
    pdf_bytes = db.Column(db.LargeBinary)  # PDF stored for review (not executed, not rendered)
    status = db.Column(db.String(20), default="in_review", nullable=False)  # failed | in_review | completed
    errors = db.Column(db.JSON)            # batch-level errors
    scope = db.Column(db.JSON)
    coverage_notes = db.Column(db.JSON)
    created_by_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    agent = db.relationship("ResearchAgent")
    records = db.relationship("ImportedRecord", back_populates="batch", cascade="all, delete-orphan")


class ImportedRecord(TimestampMixin, db.Model):
    """Staging row: one opportunity as reported by one research session."""
    id = db.Column(db.Integer, primary_key=True)
    batch_id = db.Column(db.Integer, db.ForeignKey("import_batch.id"), nullable=False, index=True)
    row_number = db.Column(db.Integer)
    payload = db.Column(db.JSON, nullable=False)  # normalised record (schema shape)
    validation_errors = db.Column(db.JSON)        # list of {field, message}
    duplicate_candidates = db.Column(db.JSON)     # list of {kind, id, name, score}
    status = db.Column(db.String(20), default="pending", nullable=False)  # pending|approved|merged|rejected
    review_notes = db.Column(db.Text)
    resulting_opportunity_id = db.Column(db.Integer, db.ForeignKey("funding_opportunity.id"))
    batch = db.relationship("ImportBatch", back_populates="records")
    resulting_opportunity = db.relationship("FundingOpportunity")

    @property
    def title(self):
        p = self.payload or {}
        return f"{p.get('grant_name') or '?'} — {p.get('funder_name') or '?'}"


class CoverageRecord(TimestampMixin, db.Model):
    """One cell of the coverage matrix (category x area)."""
    id = db.Column(db.Integer, primary_key=True)
    category_id = db.Column(db.Integer, db.ForeignKey("funding_category.id"), nullable=False)
    area_id = db.Column(db.Integer, db.ForeignKey("geographic_area.id"), nullable=False)
    last_researched_at = db.Column(db.DateTime)
    sources_investigated = db.Column(db.Integer, default=0, nullable=False)
    notes = db.Column(db.Text)
    category = db.relationship("FundingCategory")
    area = db.relationship("GeographicArea")
    __table_args__ = (db.UniqueConstraint("category_id", "area_id"),)


# ---------------------------------------------------------------- schools

class School(TimestampMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(255), nullable=False, index=True)
    urn = db.Column(db.String(10), unique=True, index=True)
    postcode = db.Column(db.String(10))
    local_authority = db.Column(db.String(120))
    district = db.Column(db.String(120))
    area_id = db.Column(db.Integer, db.ForeignKey("geographic_area.id"))  # most specific known area
    phase = db.Column(db.String(30))
    school_type = db.Column(db.String(40))
    pupils = db.Column(db.Integer)
    fsm_percent = db.Column(db.Numeric(5, 2))
    pp_percent = db.Column(db.Numeric(5, 2))  # school-level Pupil Premium %, from the published PP statement
    religious_character = db.Column(db.String(120))
    has_pta = db.Column(db.Boolean)            # None = unknown
    pta_is_registered_charity = db.Column(db.Boolean)
    pta_name = db.Column(db.String(255))
    pta_charity_number = db.Column(db.String(20))
    funding_priorities = db.Column(db.Text)
    previous_funding = db.Column(db.Text)
    other_eligibility_info = db.Column(db.Text)
    notes = db.Column(db.Text)
    # field_name -> {"basis": public_verified|school_supplied|inferred|unverified, "source": str, "recorded": iso}
    provenance = db.Column(db.JSON, default=dict)
    plan_code = db.Column(db.String(20), default="free", nullable=False)
    pilot_access_until = db.Column(db.Date)
    trust_id = db.Column(db.Integer, db.ForeignKey("trust.id"))
    area = db.relationship("GeographicArea")
    trust = db.relationship("Trust", back_populates="schools")

    def basis(self, field):
        return (self.provenance or {}).get(field, {}).get("basis", "unverified")

    def effective_plan(self, today: date | None = None):
        today = today or date.today()
        if self.pilot_access_until and self.pilot_access_until >= today:
            return "pro"
        return self.plan_code


class SchoolMatch(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey("school.id"), nullable=False, index=True)
    opportunity_id = db.Column(db.Integer, db.ForeignKey("funding_opportunity.id"), nullable=False, index=True)
    classification = db.Column(db.String(20), nullable=False)
    reasons = db.Column(db.JSON)
    missing_info = db.Column(db.JSON)
    blockers = db.Column(db.JSON)
    computed_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    rules_version = db.Column(db.String(20))
    saved = db.Column(db.Boolean, default=False, nullable=False)
    dismissed = db.Column(db.Boolean, default=False, nullable=False)
    explanation = db.Column(db.Text)  # optional AI-written explanation, reviewed
    school = db.relationship("School")
    opportunity = db.relationship("FundingOpportunity")
    __table_args__ = (db.UniqueConstraint("school_id", "opportunity_id"),)


class Application(TimestampMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey("school.id"), nullable=False)
    opportunity_id = db.Column(db.Integer, db.ForeignKey("funding_opportunity.id"), nullable=False)
    status = db.Column(db.String(20), default="idea", nullable=False)
    project_title = db.Column(db.String(255))
    project_summary = db.Column(db.Text)   # school's own words
    need_evidence = db.Column(db.Text)     # school-supplied only; never generated
    budget_lines = db.Column(db.JSON)      # [{item, amount, quote_obtained}]
    outcomes = db.Column(db.JSON)          # [{measure, target}]
    checklist = db.Column(db.JSON)         # [{item, done}]
    amount_requested = db.Column(db.Numeric(12, 2))
    submitted_on = db.Column(db.Date)      # recorded by the school; we never submit
    lead_name = db.Column(db.String(255))
    notes = db.Column(db.Text)
    school = db.relationship("School")
    opportunity = db.relationship("FundingOpportunity")
    outcome = db.relationship("FundingOutcome", uselist=False, back_populates="application",
                              cascade="all, delete-orphan")


class FundingOutcome(TimestampMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    application_id = db.Column(db.Integer, db.ForeignKey("application.id"), nullable=False, unique=True)
    result = db.Column(db.String(20), nullable=False)  # awarded | declined | partial
    amount_awarded = db.Column(db.Numeric(12, 2))
    non_cash_award = db.Column(db.Text)
    decision_date = db.Column(db.Date)
    notes = db.Column(db.Text)
    application = db.relationship("Application", back_populates="outcome")


class FundingReport(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    school_id = db.Column(db.Integer, db.ForeignKey("school.id"), nullable=False, index=True)
    generated_at = db.Column(db.DateTime, default=utcnow, nullable=False)
    report_type = db.Column(db.String(20), default="full")  # full | weekly
    includes_unverified = db.Column(db.Boolean, default=False, nullable=False)
    data = db.Column(db.JSON, nullable=False)
    school = db.relationship("School")


# ---------------------------------------------------------------- platform

class Plan(db.Model):
    code = db.Column(db.String(20), primary_key=True)
    name = db.Column(db.String(60), nullable=False)
    annual_price_gbp = db.Column(db.Numeric(8, 2))  # indicative only; no payments implemented
    features = db.Column(db.JSON)


class Setting(db.Model):
    key = db.Column(db.String(80), primary_key=True)
    value = db.Column(db.Text)

    @staticmethod
    def get(key, default=None):
        s = db.session.get(Setting, key)
        return s.value if s and s.value is not None else default

    @staticmethod
    def set(key, value):
        s = db.session.get(Setting, key) or Setting(key=key)
        s.value = None if value is None else str(value)
        db.session.add(s)


class AuditLog(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("user.id"))
    actor = db.Column(db.String(60))  # "user:1", "cli", "agent:verification"
    action = db.Column(db.String(60), nullable=False)
    entity_type = db.Column(db.String(60))
    entity_id = db.Column(db.Integer)
    details = db.Column(db.JSON)
    created_at = db.Column(db.DateTime, default=utcnow, nullable=False, index=True)
    user = db.relationship("User")
