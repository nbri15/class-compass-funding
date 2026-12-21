import json
from decimal import Decimal

from flask import Blueprint, Response, abort, flash, redirect, render_template, request, url_for
from flask_login import current_user

from .. import vocab
from ..extensions import db
from ..models import (FundingCategory, FundingOpportunity, GeographicArea, ImportBatch, ImportedRecord,
                      ProviderUsage, ResearchAgent, ResearchLog, ResearchSource, ResearchTask, SourceSnapshot)
from ..monitoring import check_source, diff_latest
from ..research import coverage as cov
from ..research import autopilot, importer
from ..research.prompts import pdf_conversion_prompt, prompt_for_agent
from ..research.providers import month_spend
from ..research.runner import run_task
from ..research.schema import RESEARCH_OUTPUT_SCHEMA
from ..security import admin_required, audit
from .helpers import f_str

bp = Blueprint("research", __name__, url_prefix="/admin/research")


# ------------------------------------------------------------ agents

@bp.route("/agents")
@admin_required
def agents():
    rows = ResearchAgent.query.order_by(ResearchAgent.id).all()
    stats = {a.id: {
        "open": ResearchTask.query.filter(ResearchTask.agent_id == a.id,
                                          ResearchTask.status.in_(["queued", "running", "awaiting_import"])).count(),
        "batches": ImportBatch.query.filter_by(agent_id=a.id).count(),
        "found": FundingOpportunity.query.filter_by(discovered_by_agent_id=a.id).count(),
        "spend": month_spend(a.id)} for a in rows}
    return render_template("agents/index.html", agents=rows, stats=stats)


@bp.route("/agents/<int:aid>", methods=["GET", "POST"])
@admin_required
def agent_edit(aid):
    a = db.session.get(ResearchAgent, aid) or abort(404)
    if request.method == "POST":
        a.name = f_str("name") or a.name
        a.description = f_str("description")
        a.prompt_template = request.form.get("prompt_template") or a.prompt_template
        prov = request.form.get("provider")
        if prov not in vocab.PROVIDERS:
            abort(400)
        a.provider = prov
        a.model = f_str("model")
        try:
            a.provider_config = json.loads(request.form.get("provider_config") or "{}")
        except json.JSONDecodeError:
            flash("Provider config must be valid JSON.", "danger")
            return redirect(url_for("research.agent_edit", aid=aid))
        a.schedule_cron = f_str("schedule_cron")
        a.schedule_interval_days = request.form.get("schedule_interval_days", type=int)
        a.enabled = bool(request.form.get("enabled"))
        try:
            a.monthly_spend_limit_gbp = Decimal(request.form.get("monthly_spend_limit_gbp") or "0")
        except Exception:
            a.monthly_spend_limit_gbp = Decimal("0")
        a.categories = FundingCategory.query.filter(FundingCategory.slug.in_(request.form.getlist("categories"))).all()
        audit("agent.updated", a, {"provider": a.provider, "model": a.model})
        db.session.commit()
        flash("Agent saved.", "success")
        return redirect(url_for("research.agents"))
    return render_template("agents/edit.html", a=a, categories=FundingCategory.query.order_by(FundingCategory.name).all())


@bp.route("/agents/<int:aid>/prompt")
@admin_required
def agent_prompt(aid):
    a = db.session.get(ResearchAgent, aid) or abort(404)
    task = db.session.get(ResearchTask, request.args.get("task", type=int)) if request.args.get("task") else None
    to_verify = None
    if a.key == "verification" and request.args.get("ids"):
        ids = [int(x) for x in request.args["ids"].split(",") if x.isdigit()]
        to_verify = FundingOpportunity.query.filter(FundingOpportunity.id.in_(ids)).all()
    return render_template("research/prompt.html", agent=a, task=task,
                           prompt=prompt_for_agent(a, task, to_verify=to_verify))


# ------------------------------------------------------------ tasks

@bp.route("/tasks", methods=["GET", "POST"])
@admin_required
def tasks():
    if request.method == "POST":
        a = db.session.get(ResearchAgent, request.form.get("agent_id", type=int)) or abort(400)
        t = ResearchTask(agent=a, title=f_str("title") or f"Research — {a.name}", instructions=f_str("instructions"),
                         category_id=request.form.get("category_id", type=int) or None,
                         area_id=request.form.get("area_id", type=int) or None,
                         priority=request.form.get("priority", type=int) or 5,
                         created_by=f"user:{current_user.id}")
        db.session.add(t)
        audit("task.created", t)
        db.session.commit()
        flash("Task queued.", "success")
        return redirect(url_for("research.tasks"))
    status = request.args.get("status")
    q = ResearchTask.query
    if status:
        q = q.filter_by(status=status)
    return render_template("research/tasks.html", rows=q.order_by(ResearchTask.created_at.desc()).limit(200).all(),
                           agents=ResearchAgent.query.all(),
                           categories=FundingCategory.query.order_by(FundingCategory.name).all(),
                           areas=GeographicArea.query.order_by(GeographicArea.name).all())


@bp.post("/tasks/<int:tid>/<action>")
@admin_required
def task_action(tid, action):
    t = db.session.get(ResearchTask, tid) or abort(404)
    if action == "cancel":
        t.status = "cancelled"
    elif action == "requeue":
        t.status, t.next_attempt_at, t.last_error = "queued", None, None
        t.alert_acknowledged = False
    elif action == "acknowledge":
        t.alert_acknowledged = True
    elif action == "run":
        db.session.commit()
        run_task(t)
        flash(f"Task {t.id}: {t.status}. {t.last_error or ''}", "info")
        return redirect(request.referrer or url_for("research.tasks"))
    elif action == "complete":
        t.status = "completed"
    else:
        abort(400)
    audit(f"task.{action}", t)
    db.session.commit()
    return redirect(request.referrer or url_for("research.tasks"))


@bp.route("/logs")
@admin_required
def logs():
    return render_template("research/logs.html",
                           rows=ResearchLog.query.order_by(ResearchLog.created_at.desc()).limit(300).all(),
                           usage=ProviderUsage.query.order_by(ProviderUsage.created_at.desc()).limit(100).all())


# ------------------------------------------------------------ imports

@bp.route("/imports")
@admin_required
def imports():
    return render_template("research/imports.html",
                           batches=ImportBatch.query.order_by(ImportBatch.created_at.desc()).all(),
                           agents=ResearchAgent.query.all(),
                           open_tasks=ResearchTask.query.filter_by(status="awaiting_import").all())


@bp.post("/imports/new")
@admin_required
def import_new():
    agent = db.session.get(ResearchAgent, request.form.get("agent_id", type=int)) if request.form.get("agent_id") else None
    task = db.session.get(ResearchTask, request.form.get("task_id", type=int)) if request.form.get("task_id") else None
    if task and not agent:
        agent = task.agent
    label = f_str("label") or "Manual import"
    up = request.files.get("file")
    pasted = request.form.get("pasted") or ""
    fname = up.filename if up and up.filename else None

    if fname and fname.lower().endswith(".pdf"):
        data = up.read()
        if not data.startswith(b"%PDF"):
            flash("That file is not a PDF.", "danger")
            return redirect(url_for("research.imports"))
        try:
            text = importer.extract_pdf_text(data)
        except Exception as e:
            text = f"[Text extraction failed: {e.__class__.__name__}]"
        b = ImportBatch(label=label, input_type="pdf", filename=fname, pdf_bytes=data, raw_content=text,
                        agent_id=agent.id if agent else None, task_id=task.id if task else None,
                        created_by_id=current_user.id, status="in_review",
                        errors=[{"field": "(pdf)", "message": "PDF stored for review. To import its findings, use "
                                 "the conversion prompt with Claude and paste the JSON as a new import."}])
        db.session.add(b)
        audit("import.pdf_stored", b)
        db.session.commit()
        return redirect(url_for("research.batch", bid=b.id))

    if fname:
        raw = up.read().decode("utf-8-sig", errors="replace")
        kind = "csv" if fname.lower().endswith(".csv") else "json"
    else:
        raw = pasted
        kind = "csv" if request.form.get("paste_format") == "csv" else "paste"
    if not raw.strip():
        flash("Nothing to import: paste the response or choose a file.", "danger")
        return redirect(url_for("research.imports"))
    doc, errs = importer.parse_csv_input(raw) if kind == "csv" else importer.parse_json_input(raw)
    batch = importer.stage_document(doc, label=label, input_type=kind, raw_content=raw, filename=fname, agent=agent,
                                    user=current_user, pre_errors=errs, task=task)
    if batch.status != "failed":
        cov.record_batch_coverage(batch)
        auto = autopilot.maybe_process(batch)
        if task:
            task.status, task.result_batch_id = "completed", batch.id
    db.session.commit()
    if batch.status == "failed":
        flash("Import failed validation — see the errors below. Nothing was imported.", "danger")
    elif auto is not None:
        flash(f"{len(auto[0])} grant(s) checked by AI and published.", "success")
        if auto[1]:
            flash("Waiting for you: " + "; ".join(f"{n} ({why})" for n, why in auto[1]), "warning")
    else:
        flash(f"{len(batch.records)} record(s) staged for review. Nothing has been published.", "success")
    return redirect(url_for("research.batch", bid=batch.id))


@bp.route("/imports/<int:bid>")
@admin_required
def batch(bid):
    b = db.session.get(ImportBatch, bid) or abort(404)
    pool = importer.duplicate_pool()
    cands = {r.id: importer.current_candidates(r, pool) for r in b.records if r.status == "pending"}
    return render_template("research/batch.html", b=b, cands=cands,
                           records=sorted(b.records, key=lambda r: (r.status != "pending", r.row_number or 0)),
                           conversion_prompt=pdf_conversion_prompt() if b.input_type == "pdf" else None)


@bp.get("/imports/<int:bid>/pdf")
@admin_required
def batch_pdf(bid):
    b = db.session.get(ImportBatch, bid) or abort(404)
    if not b.pdf_bytes:
        abort(404)
    return Response(b.pdf_bytes, mimetype="application/pdf",
                    headers={"Content-Disposition": f"attachment; filename=batch-{b.id}.pdf"})


@bp.post("/imports/<int:bid>/bulk")
@admin_required
def batch_bulk(bid):
    b = db.session.get(ImportBatch, bid) or abort(404)
    ids = {int(x) for x in request.form.getlist("record") if x.isdigit()}
    chosen = sorted((r for r in b.records if r.id in ids and r.status == "pending"), key=lambda r: r.row_number or 0)
    if not chosen:
        flash("Tick at least one grant first.", "warning")
        return redirect(url_for("research.batch", bid=bid))
    if request.form.get("action") == "reject":
        for r in chosen:
            importer.reject(r, "Rejected in bulk")
        importer.refresh_batch_status(b)
        db.session.commit()
        flash(f"{len(chosen)} rejected.", "info")
        return redirect(url_for("research.batch", bid=bid))
    res = importer.bulk_approve(chosen, current_user)
    db.session.commit()
    flash(f"{len(res['created'])} new grant(s) added, {res['merged']} matching copies merged, "
          f"{res['conflicts']} disagreement(s) kept for you to check. Nothing has been published.", "success")
    if res["skipped"]:
        flash("Left for you to review one by one: " + ", ".join(r.title for r in res["skipped"]), "warning")
    return redirect(url_for("verify.quick"))


@bp.route("/records/<int:rid>", methods=["GET", "POST"])
@admin_required
def record(rid):
    r = db.session.get(ImportedRecord, rid) or abort(404)
    if request.method == "POST":
        try:
            payload = json.loads(request.form.get("payload") or "")
            if not isinstance(payload, dict):
                raise ValueError
        except (json.JSONDecodeError, ValueError):
            flash("Payload must be a JSON object.", "danger")
            return redirect(url_for("research.record", rid=rid))
        importer.update_record_payload(r, payload)
        db.session.commit()
        flash("Record updated and re-validated.", "success")
        return redirect(url_for("research.record", rid=rid))
    cands = []
    for c in (importer.current_candidates(r) if r.status == "pending" else []):
        if c["kind"] == "opportunity":
            o = db.session.get(FundingOpportunity, c["id"])
            if o:
                cands.append((c, o, importer.diff_against(o, r.payload)))
        else:
            other = db.session.get(ImportedRecord, c["id"])
            if other:
                cands.append((c, other, None))
    return render_template("research/record.html", r=r, cands=cands)


@bp.post("/records/<int:rid>/<action>")
@admin_required
def record_action(rid, action):
    r = db.session.get(ImportedRecord, rid) or abort(404)
    if r.status != "pending":
        flash("This record has already been reviewed.", "warning")
        return redirect(url_for("research.record", rid=rid))
    try:
        if action == "approve":
            o = importer.approve_as_new(r, current_user)
            flash(f"Created draft opportunity #{o.id} (unverified, not published).", "success")
        elif action == "merge":
            o = db.session.get(FundingOpportunity, request.form.get("opportunity_id", type=int)) or abort(400)
            conflicts = importer.merge_into(r, o, current_user)
            flash(f"Merged into #{o.id}. {len(conflicts)} conflicting field(s) preserved for review.", "success")
        elif action == "reject":
            importer.reject(r, f_str("note"))
            flash("Record rejected.", "info")
        else:
            abort(400)
    except ValueError as e:
        flash(str(e), "danger")
        return redirect(url_for("research.record", rid=rid))
    importer.refresh_batch_status(r.batch)
    db.session.commit()
    nxt = ImportedRecord.query.filter_by(batch_id=r.batch_id, status="pending").order_by(ImportedRecord.row_number).first()
    return redirect(url_for("research.record", rid=nxt.id) if nxt else url_for("research.batch", bid=r.batch_id))


@bp.route("/imports/compare")
@admin_required
def compare():
    ids = [int(x) for x in request.args.getlist("batch") if x.isdigit()]
    batches = ImportBatch.query.filter(ImportBatch.id.in_(ids)).all() if ids else []
    groups = importer.compare_batches(batches) if len(batches) >= 2 else []
    multi = sum(1 for g in groups if len(g["found_by"]) > 1)
    return render_template("research/compare.html", batches=batches, groups=groups, multi=multi,
                           all_batches=ImportBatch.query.filter(ImportBatch.input_type != "pdf")
                           .order_by(ImportBatch.created_at.desc()).all())


@bp.get("/schema.json")
@admin_required
def schema_json():
    return Response(json.dumps(RESEARCH_OUTPUT_SCHEMA, indent=2), mimetype="application/json",
                    headers={"Content-Disposition": "attachment; filename=ccf-research-schema-v1.json"})


@bp.get("/template.csv")
@admin_required
def csv_template():
    return Response(importer.csv_template(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=ccf-import-template.csv"})


# ------------------------------------------------------------ coverage

@bp.route("/coverage")
@admin_required
def coverage():
    cats, rows = cov.build_matrix()
    return render_template("research/coverage.html", cats=cats, rows=rows, gaps=cov.gaps()[:30])


@bp.post("/coverage/audit")
@admin_required
def coverage_audit():
    created = cov.run_coverage_audit(max_tasks=request.form.get("max", type=int) or 10,
                                     actor=f"user:{current_user.id}")
    db.session.commit()
    flash(f"Coverage auditor created {len(created)} research task(s).", "success")
    return redirect(url_for("research.tasks"))


@bp.post("/coverage/mark")
@admin_required
def coverage_mark():
    cat = db.session.get(FundingCategory, request.form.get("category_id", type=int)) or abort(400)
    area = db.session.get(GeographicArea, request.form.get("area_id", type=int)) or abort(400)
    cov.record_research([cat.slug], [area.name], sources=request.form.get("sources", type=int) or 0,
                        note=f_str("note"))
    audit("coverage.marked", None, {"category": cat.slug, "area": area.name})
    db.session.commit()
    flash("Coverage recorded.", "success")
    return redirect(url_for("research.coverage"))


# ------------------------------------------------------------ source monitoring

@bp.route("/sources", methods=["GET", "POST"])
@admin_required
def sources():
    if request.method == "POST":
        url = f_str("url")
        if not url or not url.startswith(("http://", "https://")):
            flash("A full URL is required.", "danger")
        else:
            s = ResearchSource(name=f_str("name") or url, url=url, source_type=f_str("source_type") or "funder_page",
                               opportunity_id=request.form.get("opportunity_id", type=int) or None,
                               area_id=request.form.get("area_id", type=int) or None,
                               terms_notes=f_str("terms_notes"), approved=False, monitor_enabled=False)
            db.session.add(s)
            audit("source.created", s)
            db.session.commit()
            flash("Source added (not yet approved for monitoring).", "success")
        return redirect(url_for("research.sources"))
    return render_template("monitoring/index.html", rows=ResearchSource.query.order_by(ResearchSource.name).all(),
                           areas=GeographicArea.query.order_by(GeographicArea.name).all(),
                           opps=FundingOpportunity.query.order_by(FundingOpportunity.name).all())


@bp.post("/sources/<int:sid>/<action>")
@admin_required
def source_action(sid, action):
    s = db.session.get(ResearchSource, sid) or abort(404)
    if action == "approve":
        s.approved, s.monitor_enabled = True, True
    elif action == "disable":
        s.monitor_enabled = False
    elif action == "check":
        if not s.approved:
            flash("Approve the source first (confirm its terms permit automated checks).", "warning")
            return redirect(url_for("research.sources"))
        try:
            res = check_source(s)
            flash(f"Checked: {res}", "info")
        except Exception as e:
            flash(f"Check failed: {e.__class__.__name__}", "danger")
    elif action == "reviewed":
        for snap in s.snapshots.filter_by(reviewed=False).all():
            snap.reviewed = True
    else:
        abort(400)
    audit(f"source.{action}", s)
    db.session.commit()
    return redirect(request.referrer or url_for("research.sources"))


@bp.route("/sources/<int:sid>")
@admin_required
def source_detail(sid):
    s = db.session.get(ResearchSource, sid) or abort(404)
    return render_template("monitoring/detail.html", s=s, diff=diff_latest(s),
                           snaps=s.snapshots.order_by(SourceSnapshot.fetched_at.desc()).limit(10).all())
