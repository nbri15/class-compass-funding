# Class Compass Funding: architecture, schema and phased plan

## 1. Principles

1. **The verified funding database is the asset.** AI providers can be swapped. Every record keeps where it came from, when it was last checked, and its verification history.
2. **Unknown is not eligible.** `NULL` means *unknown* everywhere. For list fields, `NULL` means unknown and `[]` means explicitly none. The matcher turns unknowns into "Further information needed", never into a pass.
3. **Nothing publishes itself.** Imports and agent output go to staging. Approved records start as `draft` + `unverified`. Publishing needs a verified record with no open conflicts and no re-verification flag, plus an official URL and geography.
4. **Research once, match many.** Each grant is researched and verified once, centrally. Matching is deterministic Python run against every school profile, with no AI call per school.
5. **Untrusted input stays data.** Pasted replies, PDFs and web pages are parsed as data and displayed escaped. They are never executed or followed as instructions. Agents cannot run commands, send messages or spend money without a configured limit.

## 2. Components

```
                ┌──────────────────────────── Admin (Flask, server-rendered) ─────────────────────────────┐
                │ Dashboard · Funding DB · Agents · Task queue · Imports · Verification · Coverage ·       │
                │ Source monitoring · Schools · Reports · Settings · Audit                                 │
                └──────────────┬───────────────────────────────┬───────────────────────────┬──────────────┘
                               │                               │                           │
  Prompt generator ──copy──▶ Claude (your subscription) ──paste──▶ Importer ──▶ Staging (ImportedRecord)
  (per agent / task)                                             (JSON/CSV/PDF,     │  validation errors
                                                                  schema v1.0)      │  duplicate candidates
                                                                                    ▼
                                                       Review: approve / merge (conflicts kept) / reject
                                                                                    ▼
  Source monitor (plain Python, hashes) ──flags──▶ FundingOpportunity (draft, unverified) ──▶ Verification
  Coverage auditor (plain Python) ──creates──▶ ResearchTask queue ◀── Job runner (retries,      │ (manual, evidence
  Provider layer: manual | script | anthropic | openai | gemini | ollama   timeouts, spend caps) │  required)
                                                                                    ▼
                                    Published + verified ──▶ Matching engine (deterministic) ──▶ School portal,
                                                                                                 reports, applications
```

- **Stack:** Python 3.12+, Flask, SQLAlchemy 2, Alembic (Flask-Migrate), PostgreSQL on Supabase, Bootstrap 5 via CDN, gunicorn on Render.
- **Separation from Tracker-V2:** separate repository, Render service, Supabase project and secret key. There is no shared code or database.
- **Scheduling:** Render cron jobs are paid, so scheduled work uses CLI commands (`flask run-jobs`, `monitor-sources`, `coverage-audit`, `match-all`, `weekly-reports`). You can run them from your Mac, from the included (disabled) GitHub Actions workflow, or from a Render cron job later.

## 3. Database schema (main tables)

| Table | Purpose / key fields |
|---|---|
| `funder` | Grant provider: name, type, website |
| `funding_opportunity` | Name, funder, description; min/max award and award type (cash, equipment, training, in-kind, mixed); opening and closing dates, rolling flag, date notes, status; geographic scope and notes; eligible phases, school types and applicant types (JSON, NULL = unknown); FSM/PP minimums, deprivation, match funding; eligible and excluded spend; AI-drafting and third-party-writer policies; source and application URLs; evidence (JSON); last checked; verification and publication status; needs-reverification flag; workload; discovering agent; origin batch; `programme_key`, `round_label` and `superseded_by_id` for historical rounds |
| `opportunity_geography` | Include, exclude or priority rules linking an opportunity to `geographic_area` |
| `geographic_area` | UK › Great Britain › England › region › county › district hierarchy (Lancashire seeded in full); expandable UK-wide |
| `eligibility_criterion` | Extra criteria, e.g. "3 unrelated trustees" or "within 3 miles"; may require confirmation |
| `field_conflict` | Conflicting values from different sources, preserved until resolved |
| `verification_record` | Verification history: who or what, method, outcome, fields checked, evidence URL and quote; agent proposals start unaccepted |
| `funding_category` | 20 categories (sport, trips, STEM, reading, SEND, outdoor learning, …) |
| `research_agent` | Five agents: prompt template, provider, model, provider config, categories, schedule, monthly spend limit |
| `research_task` | Shared queue: status, priority, attempts, backoff, errors, dedupe key, result batch, alert acknowledgement |
| `research_source` | Monitored official pages: approval, interval, last hash, failure count |
| `source_snapshot` | Normalised page text plus hash per detected change |
| `research_log`, `provider_usage` | Job logs; tokens and cost per call |
| `import_batch`, `imported_record` | Staging: raw input, PDF bytes, field-level errors, duplicate candidates, review status |
| `coverage_record` | Category × area: last researched, sources investigated |
| `school` | URN, name, postcode, LA, district, area, phase, type, pupils, FSM %, PP %, religious character, PTA status, priorities, previous funding; `provenance` JSON per field (publicly verified, school-supplied, inferred, unverified); plan and pilot dates; trust |
| `trust`, `user` | MAT accounts; admin and school users (hashed passwords, lockout) |
| `school_match` | Classification, reasons, missing info, blockers, rules version, saved/dismissed |
| `application`, `funding_outcome` | Planning (project, need in the school's words, budget lines, outcomes, checklist), status, recorded outcome |
| `funding_report` | Stored report snapshots (JSON) |
| `plan`, `setting`, `audit_log` | Indicative plans (no payments), global spend limit, full audit trail |

## 4. Matching rules (rules-1.0)

Rules are evaluated in this order. The worst result wins.

- **Ineligible** if the grant is discontinued, past its closing date, or closed. Also ineligible if the school's area is excluded or outside every included area; if the phase or school type is not listed; or if applicants exclude schools (a PTA-only grant with no PTA, or church/charity-only). FSM or PP below a stated minimum is ineligible too.
- **Upcoming** if the opening date is in the future or the status is upcoming.
- **Further information needed** if any hard rule cannot be checked: unknown status, geography, phases, applicant types, or school FSM/PP/PTA where a rule needs them.
- **Potential** if the grant is reachable only via the PTA, has extra criteria to confirm, is deprivation-weighted, has an unpublished closing date, is unverified, has open conflicts, or needs match funding.
- **Strong** if everything above passes with known data and the school can apply directly.

No probabilities of success are calculated anywhere.

## 5. Phased implementation plan

| # | Phase | Status in this build |
|---|---|---|
| 1 | Database and migrations | Done (Alembic initial migration; tested on SQLite and PostgreSQL 16) |
| 2 | Authentication and admin dashboard | Done |
| 3 | Funding opportunity management | Done (CRUD, geography rules, criteria, rounds, publish gate) |
| 4 | Standardised research prompts | Done (5 agents, schema v1.0, PDF conversion prompt) |
| 5 | Manual research imports | Done (paste, JSON, CSV, PDF storage; field-level errors) |
| 6 | Verification and duplicate detection | Done (verification queue, conflicts, batch comparison) |
| 7 | Research coverage dashboard | Done (matrix + deterministic auditor creating tasks) |
| 8 | School profiles | Done (provenance per field, GIAS CSV import, Barrow test school) |
| 9 | Funding matching engine | Done (deterministic, tested against the specified cases) |
| 10 | Personalised funding reports | Done (printable HTML, stored snapshots, weekly CLI) |
| 11 | Website monitoring | Done (approved sources only, robots.txt, hashing, diffs); not run against live sites from the build environment |
| 12 | Optional automated AI integrations | Scaffolded: provider classes, spend caps, usage tracking, retries. API providers not exercised against live APIs |
| 13 | Customer-facing website | Early version: school dashboard, opportunity pages, saved items, applications |
| 14 | Subscription functionality | Plans, pilot access and feature gating only. No payments (by design) |

**Next recommended steps:** verify the Tier A opportunities from the two reports and publish them; get the head's answers to the open profile questions; run 3–5 pilot schools; then decide whether paid API automation is worth switching on.
