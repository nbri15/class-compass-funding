"""Job queue runner for research tasks. Run by `flask run-jobs` from a scheduler
(local cron/launchd, GitHub Actions, or a Render cron job). Safe to run repeatedly.

Agents never execute commands, send communications or spend money without a configured limit.
Results are staged for human review only.
"""
import concurrent.futures as cf
from datetime import timedelta

from flask import current_app

from ..extensions import db
from ..models import ResearchAgent, ResearchLog, ResearchTask, utcnow
from ..security import audit
from . import importer
from .prompts import prompt_for_agent
from .providers import ProviderUnavailable, SpendLimitReached, check_spend_allowed, get_provider, record_usage


def log(task, msg, level="info"):
    db.session.add(ResearchLog(task_id=task.id if task else None, level=level, message=msg))


def due_tasks(limit=5, now=None):
    now = now or utcnow()
    return (ResearchTask.query.filter(ResearchTask.status == "queued")
            .filter((ResearchTask.next_attempt_at.is_(None)) | (ResearchTask.next_attempt_at <= now))
            .order_by(ResearchTask.priority, ResearchTask.created_at).limit(limit).all())


def run_task(task, timeout=None):
    timeout = timeout or current_app.config["JOB_TIMEOUT_SECONDS"]
    agent = task.agent
    task.status = "running"
    task.started_at = utcnow()
    task.attempts += 1
    db.session.commit()
    try:
        if not agent.enabled:
            raise ProviderUnavailable("Agent is disabled")
        provider = get_provider(agent)
        if agent.provider == "manual":
            task.status = "awaiting_import"
            log(task, "Manual provider: generate the prompt, run it in Claude, then import the response.")
            db.session.commit()
            return task
        if not provider.available():
            raise ProviderUnavailable(f"Provider {agent.provider} not configured (missing key/endpoint)")
        check_spend_allowed(agent)
        prompt = prompt_for_agent(agent, task)
        with cf.ThreadPoolExecutor(max_workers=1) as ex:
            fut = ex.submit(provider.run, prompt, timeout)
            result = fut.result(timeout=timeout + 5)
        record_usage(agent, task, result)
        doc, errs = importer.parse_json_input(result.text or "")
        batch = importer.stage_document(doc, label=f"{agent.name} — task {task.id}", input_type="json",
                                        raw_content=result.text, agent=agent, pre_errors=errs, task=task)
        task.result_batch_id = batch.id
        task.status = "completed" if batch.status != "failed" else "failed"
        if batch.status == "failed":
            task.last_error = "Provider response failed validation; see import batch."
        task.finished_at = utcnow()
        log(task, f"Staged batch {batch.id} with {len(batch.records)} record(s) for review.")
        audit("task.completed", task, {"batch": batch.id}, actor=f"agent:{agent.key}")
    except SpendLimitReached as e:
        task.status = "failed"
        task.last_error = str(e)
        task.finished_at = utcnow()
        log(task, str(e), "warning")
    except Exception as e:  # retry with backoff
        db.session.rollback()
        task = db.session.get(ResearchTask, task.id)
        task.last_error = f"{e.__class__.__name__}: {str(e)[:500]}"
        if task.attempts < task.max_attempts and not isinstance(e, ProviderUnavailable):
            task.status = "queued"
            task.next_attempt_at = utcnow() + timedelta(minutes=10 * (2 ** (task.attempts - 1)))
            log(task, f"Attempt {task.attempts} failed; retry scheduled. {task.last_error}", "warning")
        else:
            task.status = "failed"
            task.finished_at = utcnow()
            log(task, f"Failed permanently: {task.last_error}", "error")
    db.session.commit()
    return task


def run_due(limit=5):
    done = []
    for t in due_tasks(limit):
        done.append(run_task(t))
    return done


def schedule_agents(now=None):
    """Queue a routine task for each enabled agent whose interval has elapsed."""
    now = now or utcnow()
    created = []
    for a in ResearchAgent.query.filter_by(enabled=True).all():
        if not a.schedule_interval_days:
            continue
        last = (ResearchTask.query.filter_by(agent_id=a.id, created_by="scheduler")
                .order_by(ResearchTask.created_at.desc()).first())
        if last and last.created_at > now - timedelta(days=a.schedule_interval_days):
            continue
        t = ResearchTask(agent=a, title=f"Scheduled run — {a.name}", created_by="scheduler", priority=5,
                         dedupe_key=f"sched:{a.key}:{now.date()}")
        db.session.add(t)
        created.append(t)
    db.session.commit()
    return created


def failed_alerts():
    return (ResearchTask.query.filter_by(status="failed", alert_acknowledged=False)
            .order_by(ResearchTask.finished_at.desc()).all())
