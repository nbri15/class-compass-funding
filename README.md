# Class Compass Funding (MVP)

A funding intelligence platform for UK primary schools. It is a separate app from Class Compass / Tracker-V2 and uses its own repo, Render service and Supabase project.

The app researches each grant once centrally, verifies it against the funder's own page, and then matches it to every school profile with deterministic rules. Phase 1 needs no paid AI: you generate prompts here, run them in your Claude subscription, and paste the JSON back.

See `docs/ARCHITECTURE.md` for the architecture, the full schema, the matching rules and the phased plan.

## What is implemented

- **Database and migrations**: 29 tables and one Alembic migration. Tested on SQLite and PostgreSQL 16.
- **Accounts**: separate admin and school accounts. Passwords are hashed, there is a login lockout and CSRF protection, server-side access checks, security headers and an audit log.
- **Funding database**: create and edit opportunities with every requested field. Unknown values are recorded explicitly. You can add geography rules, extra criteria and historical rounds. A publish gate allows publishing only verified records with no open conflicts.
- **Five research agents**: each has an editable prompt, a provider (manual, script, Anthropic, OpenAI, Gemini or Ollama), a model, categories, a schedule and a spend limit. They share one task queue.
- **Research imports**: paste Claude's reply (code fences and chatter are stripped), or upload JSON, CSV or PDF. Errors are shown per field. Records are staged and nothing is published automatically. You approve, merge or reject each record. Merging keeps conflicting values for review. You can compare several research sessions side by side.
- **Verification queue**: verifying a record requires the official URL plus checks of dates, amounts, eligibility and the writing policy. Every check is kept as history. Proposals from the verification agent never verify a record on their own.
- **Bulk approve**: tick several imported grants and approve them together. Likely copies in other imports are merged automatically and disagreements are kept.
- **Hands-off publishing**: grants an AI check confirms on the funder's own page are published automatically and labelled "checked by AI". Uncertain ones are held. Switch it off in Settings. New files in `checked/` are imported on each deploy.
- **Quick verify**: one screen per grant, nearest deadline first: open the funder's page, tick to say it matches, publish.
- **Coverage matrix**: category × area (UK to Lancashire districts), showing when each cell was last researched or verified and where the gaps are. The coverage auditor creates research tasks for gaps without any AI.
- **Source monitoring**: plain Python. It obeys robots.txt, waits politely between requests to the same site, and hashes normalised page text so unchanged pages are skipped. A change flags the linked grants for re-verification and shows a diff.
- **School profiles**: every field records its basis (publicly verified, school-supplied, inferred or unverified). One button loads every open state primary in an area from the government register (GIAS); Lancashire loads by itself on deploy and refreshes monthly. Barrow URC Primary is the test school, using public school-level data only.
- **Matching engine**: Strong / Potential / Upcoming / Further information needed / Ineligible, with reasons, missing information and blockers.
- **Reports**: printable per-school reports. The admin draft version can include unverified records, clearly marked. Schools only ever see verified, published grants.
- **Application support**: checklists, budget and outcome planning, and status tracking. A drafting gate blocks draft help unless the funder's recorded policy permits it (unknown counts as not permitted). The app never submits anything.
- **Plans**: Free, Standard (£149), Pro (£249) and MAT, plus free pilot access. No payments.
- **Both initial reports**: converted into the standard JSON (`seed_data/`) and staged automatically as two review batches.

**Tests:** 81 automated tests pass (`python -m pytest -q`). They cover the specified matching rules, imports and errors, duplicate detection across the two reports, the publish and verify gates, access control, CSRF, lockout, monitoring, the job queue, retries and spend caps. Every admin page was also loaded under test. I also ran migrations, both seed imports, merging, matching and a production-mode login with gunicorn against a local PostgreSQL 16. It is now deployed on Render with Supabase (PostgreSQL 17).

## Run it on your Mac

```bash
cd class-compass-funding
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env          # set ADMIN_EMAIL and ADMIN_INITIAL_PASSWORD (10+ chars)
export FLASK_APP=wsgi.py
flask db upgrade
flask seed-reference          # areas, categories, 5 agents, plans, Barrow test school
flask seed-reports            # stages the two Barrow reports for review
flask run                     # http://127.0.0.1:5000 and log in with ADMIN_EMAIL
```

## Deploy (free tiers, separate from Tracker-V2)

1. **GitHub:** create a new repository, e.g. `class-compass-funding`. Push this folder to it. `.gitignore` already excludes `.env` and the local database.
2. **Supabase:** create a **new project** (don't reuse the Tracker one). Go to Connect, then **Session pooler**, and copy the URI. Add `?sslmode=require` to the end. The direct connection is IPv6-only and usually fails from Render.
3. **Render:** New, then Blueprint, then pick the new repo. `render.yaml` creates a free web service. When asked, set:
   - `DATABASE_URL`: the Supabase pooler URI
   - `ADMIN_EMAIL` and `ADMIN_INITIAL_PASSWORD`: your first login
   - `SECRET_KEY` is generated for you, and `APP_ENV=production` is already set.
4. The start command runs the migrations, the reference seed and the report staging, then starts gunicorn. It is safe to run on every deploy.
5. Log in, change your password (top right), then **delete `ADMIN_INITIAL_PASSWORD` in Render**.

Notes: free Render services sleep when idle, so the first request takes about 30–60 seconds. Free Supabase projects pause after a week without activity. Back up with `scripts/backup_db.sh` (pg_dump from your Mac) or with Settings, then Download backup (JSON).

## What to test first

1. **Dashboard**: about 50 records should be waiting for review, with coverage gaps shown.
2. **Research → Research imports → Compare** batches 1 and 2. These are found by both reports: Tesco, Ernest Cook, LtL, Woodland Trust, Ford, Awards for All, HARP and Fort Vale. Conflicts are highlighted. For example, Ford is listed at £3,000 in one report and £4,000 in the other, and closed in one but open in the other.
3. **Open batch 1** and approve a few records. Then open batch 2 and **merge** the duplicates into those records. Check that the conflicts appear on the opportunity page.
4. **Verification queue**: verify one grant against the funder's page, e.g. Alice's WonderDance (closes 6 Jan 2027). While you're on its page, set phases and geography, then publish it.
5. **Schools → Barrow URC**: check the matches and generate an admin draft report. Then open **School view** to see what a school would see (verified + published only).
6. **Research agents**: generate a prompt, run it in Claude, and paste the reply into Research imports.
7. Create a school login under Settings → Accounts. Check it can't reach `/admin` or another school's page.

## CLI commands

`seed-reference`, `seed-reports`, `create-admin`, `run-jobs`, `monitor-sources`, `coverage-audit`, `match-all`, `weekly-reports` (stores snapshots and sends nothing), `export-backup`, `import-gias <csv> --la Lancashire`.

## Known limitations

- The main admin pages have been checked in Chrome on a desktop. Phone layouts have not been checked page by page.
- The Anthropic/OpenAI/Gemini/Ollama provider calls follow the documented request formats but were **not** run against live APIs. They stay off until a key is set **and** both the global and per-agent spend limits are above £0.
- The source monitor was tested with simulated pages, not live funder sites. Candidate sources from the reports are seeded unapproved, so check each site's terms before approving it.
- Every seeded opportunity is unverified. Both reports call themselves "verified", but that is recorded only as a claim. Several URLs come from the reports and may be imperfect.
- Some reported values can't be encoded fully yet, e.g. radius rules ("within 3 miles of …") and city areas outside the seeded geography. They become "check" criteria instead.
- PDF import stores the PDF and extracts its text for review. Turning a PDF into records goes through the conversion prompt (Claude); there is no automatic parsing.
- Weekly reports are stored, not emailed. There is no outbound email by design.
- School users and MATs work, but the school portal is an early version (phase 13).

## Files

`app/models.py` holds the schema. `app/matching.py` is the rules engine. `app/research/` covers the schema, prompts, importer, deduplication, coverage, providers and runner. `app/monitoring.py` is the source monitor. `app/views/` holds the routes and `app/templates/` the UI. `seed_data/` has both reports as JSON, built by `scripts/build_seed_data.py`. `tests/` holds the 81 tests, and `docs/ARCHITECTURE.md` the design. Deployment uses `render.yaml` and `.github/workflows/`.
