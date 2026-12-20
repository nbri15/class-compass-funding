"""Application support: checklists, planning scaffolds, and the drafting-permission gate.

Hard rules:
- Never submit an application (we only record what the school tells us it submitted).
- Never fabricate needs, finances, evidence or outcomes: drafting prompts use only school-entered text
  and leave placeholders where information is missing.
- Draft text is offered only where the funder's recorded policy PERMITS it. Unknown = not permitted.
"""


def drafting_permission(opp):
    """Return (allowed: bool, mode: str, reason: str). mode: drafts | frameworks_only."""
    ai, tp = opp.ai_drafting_policy, opp.third_party_writing_policy
    if tp == "prohibited":
        return False, "frameworks_only", ("This funder does not accept applications written by consultants, "
                                          "bid writers or other third parties. The school must write it. "
                                          "We provide checklists and planning tools only.")
    if ai == "prohibited":
        return False, "frameworks_only", "This funder prohibits AI-written applications."
    if ai == "applicant_must_write":
        return False, "frameworks_only", ("The funder requires the applicant to write the application. "
                                          "Structure and checklists only.")
    if ai == "unknown" or tp == "unknown":
        return False, "frameworks_only", ("The funder's policy on AI or third-party writing has not been "
                                          "verified, so draft text is withheld. Planning tools only.")
    if ai == "permitted" and tp == "permitted":
        return True, "drafts", "Funder policy (as recorded) permits assisted drafting. The school must review."
    return False, "frameworks_only", "Drafting not confirmed as permitted."


def default_checklist(opp):
    items = [
        "Read the funder's full guidance and FAQs on the official page",
        "Confirm the school (or PTA) is an eligible applicant",
        "Confirm the closing date on the official page",
        "Agree the project with the headteacher / governors",
        "Get written quotes for every budget line",
        "Confirm no costs will be incurred before an award (unless the funder allows it)",
        "Name a project lead",
        "Prepare evidence of need in the school's own words (no pupil-identifiable data)",
        "Check photo consent before using any images",
    ]
    if opp.eligible_applicant_types and "pta" in opp.eligible_applicant_types and \
            "school" not in opp.eligible_applicant_types:
        items.insert(1, "PTA: constitution, trustee/committee list, bank account in PTA name, latest accounts")
    if opp.match_funding_required == "yes":
        items.append("Confirm match funding source and amount")
    for c in opp.criteria:
        items.append(f"Confirm: {c.description}")
    if opp.third_party_writing_policy == "prohibited" or opp.ai_drafting_policy in ("prohibited",
                                                                                   "applicant_must_write"):
        items.append("Application must be written by school staff/governors (funder rule)")
    items.append("Submit through the funder's official site (Class Compass never submits for you)")
    return [{"item": i, "done": False} for i in items]


def drafting_prompt(app):
    """Copyable prompt for a permitted draft. Uses only school-entered facts; placeholders otherwise."""
    allowed, _, reason = drafting_permission(app.opportunity)
    if not allowed:
        return None
    o, s = app.opportunity, app.school
    budget = "\n".join(f"- {b.get('item')}: £{b.get('amount')}" for b in (app.budget_lines or [])) or "[BUDGET NOT YET ENTERED]"
    outcomes = "\n".join(f"- {x.get('measure')}: {x.get('target')}" for x in (app.outcomes or [])) or "[OUTCOMES NOT YET ENTERED]"
    return f"""Help me structure a draft application to "{o.name}" ({o.funder.name}).
Funder guidance URL: {o.source_url or '[not recorded]'}

STRICT RULES: Use ONLY the facts below. Do not invent needs, statistics, finances, evidence, quotes or
outcomes. Where information is missing write [SCHOOL TO COMPLETE: ...]. Keep it in plain English.
The school will rewrite and approve everything before submission.

School: {s.name} ({s.phase or 'phase not recorded'}, {s.local_authority or 'LA not recorded'})
Project title: {app.project_title or '[SCHOOL TO COMPLETE]'}
Project summary (school's words): {app.project_summary or '[SCHOOL TO COMPLETE]'}
Evidence of need (school's words): {app.need_evidence or '[SCHOOL TO COMPLETE]'}
Budget:
{budget}
Intended outcomes:
{outcomes}
"""
