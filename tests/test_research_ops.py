from app.extensions import db
from app.models import FundingOpportunity, ResearchAgent, ResearchSource, ResearchTask, Setting
from app.monitoring import check_source, html_to_text
from app.research.coverage import gaps, run_coverage_audit
from app.research.prompts import prompt_for_agent
from app.research.providers import register_script
from app.research.runner import run_task
from tests.factories import make_opp


def test_prompts_render_for_all_agents(app):
    for a in ResearchAgent.query.all():
        p = prompt_for_agent(a)
        assert "[[" not in p, a.key
        assert '"schema_version"' in p and "Never guess" in p


def test_manual_provider_awaits_import(app):
    a = ResearchAgent.query.filter_by(key="national").first()
    t = ResearchTask(agent=a, title="t")
    db.session.add(t)
    db.session.commit()
    assert run_task(t).status == "awaiting_import"


def test_paid_provider_blocked_at_zero_limit(app, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "dummy")
    a = ResearchAgent.query.filter_by(key="national").first()
    a.provider, a.model = "anthropic", "any-model"
    t = ResearchTask(agent=a, title="t")
    db.session.add(t)
    db.session.commit()
    t = run_task(t)
    assert t.status == "failed" and "limit" in t.last_error.lower()


def test_script_provider_failure_retries_then_fails(app):
    @register_script("boom")
    def boom(agent, prompt):
        raise RuntimeError("network down")
    a = ResearchAgent.query.filter_by(key="regional").first()
    a.provider, a.provider_config = "script", {"script": "boom"}
    t = ResearchTask(agent=a, title="t", max_attempts=2)
    db.session.add(t)
    db.session.commit()
    t = run_task(t)
    assert t.status == "queued" and t.next_attempt_at is not None
    t.next_attempt_at = None
    t = run_task(t)
    assert t.status == "failed"


def test_script_provider_output_is_staged_not_published(app):
    import json
    from app.research.schema import EXAMPLE_OPPORTUNITY

    @register_script("ok")
    def ok(agent, prompt):
        return json.dumps({"schema_version": "1.0", "research_date": "2026-12-20",
                           "opportunities": [EXAMPLE_OPPORTUNITY]})
    a = ResearchAgent.query.filter_by(key="regional").first()
    a.provider, a.provider_config = "script", {"script": "ok"}
    t = ResearchTask(agent=a, title="t")
    db.session.add(t)
    db.session.commit()
    t = run_task(t)
    assert t.status == "completed" and t.result_batch_id
    assert FundingOpportunity.query.count() == 0


def test_coverage_audit_creates_tasks_once(app):
    assert gaps()  # nothing researched yet: every cell is a gap
    first = run_coverage_audit(max_tasks=5)
    db.session.commit()
    second = run_coverage_audit(max_tasks=5)
    db.session.commit()
    assert len(first) == 5
    assert not {t.dedupe_key for t in first} & {t.dedupe_key for t in second}


def test_monitor_hashing_and_change_flag(app):
    o = make_opp("Watched")
    src = ResearchSource(name="s", url="https://example.org/grant", approved=True, monitor_enabled=True,
                         opportunity_id=o.id)
    db.session.add(src)
    db.session.commit()
    pages = iter(["<p>Closes 6 January</p><script>x()</script>", "<p>Closes  6 January</p>",
                  "<p>Closes 31 January</p>"])
    fetch = lambda url: (200, html_to_text(next(pages)), None)
    assert check_source(src, fetch) == "baseline"
    assert check_source(src, fetch) == "unchanged"  # whitespace-only difference ignored
    assert o.needs_reverification is False
    assert check_source(src, fetch) == "changed"
    assert o.needs_reverification is True


def test_monitor_records_errors(app):
    src = ResearchSource(name="s", url="https://example.org/x", approved=True, monitor_enabled=True)
    db.session.add(src)
    db.session.commit()
    assert check_source(src, lambda u: (None, None, "blocked_by_robots")) == "blocked_by_robots"
    assert src.consecutive_failures == 1
