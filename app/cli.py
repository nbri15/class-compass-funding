import getpass
import json
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import click

from .extensions import db


def register_cli(app):

    @app.cli.command("seed-reference")
    def seed_reference():
        """Geography, categories, the five agents, plans, candidate sources, test school."""
        from .seed import seed_all
        seed_all()
        click.echo("Reference data seeded.")

    @app.cli.command("seed-reports")
    def seed_reports():
        """Stage the two initial research reports (Barrow URC) as import batches for review."""
        from .research.coverage import record_batch_coverage
        from .research.importer import parse_json_input, stage_document
        from .models import ImportBatch
        base = Path(__file__).resolve().parent.parent / "seed_data"
        for fn, label in (("report_a_funding_report.json", "Initial report A — 'Funding Report' (15 pages)"),
                          ("report_b_funding_audit.json", "Initial report B — 'School funding audit' (7 pages)")):
            if ImportBatch.query.filter_by(filename=fn).first():
                click.echo(f"Already staged: {fn}")
                continue
            text = (base / fn).read_text(encoding="utf-8")
            doc, errs = parse_json_input(text)
            batch = stage_document(doc, label=label, input_type="json", raw_content=text, filename=fn,
                                   pre_errors=errs)
            record_batch_coverage(batch)
            db.session.commit()
            bad = sum(1 for r in batch.records if r.validation_errors)
            dup = sum(1 for r in batch.records if r.duplicate_candidates)
            click.echo(f"{fn}: {len(batch.records)} records staged ({bad} with errors, {dup} with duplicate "
                       f"candidates). Batch errors: {len(batch.errors or [])}")
        _import_checked()
        _refresh_schools()

    def _refresh_schools(la="Lancashire", every_days=30):
        """Load the area's primary schools on deploy, at most monthly. A failure never stops the site."""
        from .models import ResearchLog, Setting
        from .schools_import import fetch_gias
        last = Setting.get(f"gias_loaded:{la.lower()}")
        if app.config.get("TESTING") or (last and (date.today() - date.fromisoformat(last)).days < every_days):
            return
        try:
            c, u, _, _ = fetch_gias(la)
            db.session.commit()
            click.echo(f"{la} schools: {c} added, {u} updated")
        except Exception as e:
            db.session.rollback()
            click.echo(f"{la} schools not loaded: {e}")
            db.session.add(ResearchLog(level="warning", message=f"{la} schools not loaded: {str(e)[:900]}"))
            db.session.commit()

    def _import_checked():
        """Import AI-checked grant files from checked/ once each, publishing those that pass the rules."""
        from .models import ImportBatch
        from .research import autopilot
        from .research.coverage import record_batch_coverage
        from .research.importer import parse_json_input, stage_document
        for path in sorted((Path(__file__).resolve().parent.parent / "checked").glob("*.json")):
            if ImportBatch.query.filter_by(filename=path.name).first():
                continue
            text = path.read_text(encoding="utf-8")
            doc, errs = parse_json_input(text)
            batch = stage_document(doc, label=f"AI check {path.stem}", input_type="json", raw_content=text,
                                   filename=path.name, pre_errors=errs)
            if batch.status != "failed":
                record_batch_coverage(batch)
                res = autopilot.maybe_process(batch)
                if res is not None:
                    click.echo(f"{path.name}: {len(res[0])} published, {len(res[1])} held")
            db.session.commit()

    @app.cli.command("import-checked")
    def import_checked():
        """Import new files from checked/."""
        _import_checked()

    @app.cli.command("create-admin")
    @click.option("--email", prompt=True)
    def create_admin(email):
        from .models import User
        pw = getpass.getpass("Password (min 10 chars): ")
        u = User.query.filter_by(email=email.lower()).first() or User(email=email.lower())
        u.role = "admin"
        u.set_password(pw)
        db.session.add(u)
        db.session.commit()
        click.echo("Admin saved.")

    @app.cli.command("run-jobs")
    @click.option("--limit", default=5)
    def run_jobs(limit):
        """Run due research tasks (queue, retries, timeouts)."""
        from .research.runner import run_due, schedule_agents
        schedule_agents()
        for t in run_due(limit):
            click.echo(f"task {t.id}: {t.status} {t.last_error or ''}")

    @app.cli.command("monitor-sources")
    @click.option("--limit", default=50)
    def monitor_sources(limit):
        """Check approved funder pages for changes (hash-based)."""
        from .monitoring import run_monitor
        for sid, res in run_monitor(limit).items():
            click.echo(f"source {sid}: {res}")

    @app.cli.command("coverage-audit")
    def coverage_audit():
        from .research.coverage import run_coverage_audit
        tasks = run_coverage_audit()
        db.session.commit()
        click.echo(f"{len(tasks)} research task(s) created.")

    @app.cli.command("match-all")
    def match_all():
        from .matching import match_all_schools
        n = match_all_schools()
        db.session.commit()
        click.echo(f"Matched {n} school(s).")

    @app.cli.command("weekly-reports")
    def weekly_reports():
        """Store a weekly report snapshot for each school with an account (no emails are sent)."""
        from .models import School, User
        from .reports import build_report
        ids = {u.school_id for u in User.query.filter(User.school_id.isnot(None)).all()}
        for s in School.query.filter(School.id.in_(ids)).all():
            build_report(s, report_type="weekly")
        db.session.commit()
        click.echo(f"Weekly reports stored for {len(ids)} school(s).")

    @app.cli.command("export-backup")
    @click.argument("path", default="backup.json")
    def export_backup(path):
        """Logical JSON backup of every table (password hashes excluded)."""
        Path(path).write_text(json.dumps(dump_all(), default=_json_default, indent=1), encoding="utf-8")
        click.echo(f"Backup written to {path}")

    @app.cli.command("import-gias")
    @click.argument("csv_path")
    @click.option("--la", default="Lancashire", help="Only import this local authority ('' for all)")
    def import_gias(csv_path, la):
        from .schools_import import import_gias_csv
        text = Path(csv_path).read_text(encoding="cp1252", errors="replace")
        c, u, s, errs = import_gias_csv(text, la_filter=la or None)
        db.session.commit()
        click.echo(f"created {c}, updated {u}, skipped {s}, errors {len(errs)}")


def _json_default(o):
    if isinstance(o, (date, datetime)):
        return o.isoformat()
    if isinstance(o, Decimal):
        return float(o)
    if isinstance(o, bytes):
        return f"<{len(o)} bytes>"
    return str(o)


def dump_all():
    out = {}
    for table in db.metadata.sorted_tables:
        rows = db.session.execute(table.select()).mappings().all()
        clean = []
        for r in rows:
            d = dict(r)
            d.pop("password_hash", None)
            d.pop("pdf_bytes", None)
            clean.append(d)
        out[table.name] = clean
    return out
