# Skills Content Studio

Skills Content Studio by Magic EdTech is a skills-first, AI-enabled content production workflow. A Program moves through eight stages, from the labor-market skills map to a live release. Then a 12-month loop of measuring and improving begins. People co-edit every artifact live and approve it at named gates. Every decision is recorded.

| Stage | What the AI layer does | What people decide |
|---|---|---|
| 1 Define skills | Lightcast occupation, job-postings demand, extraction with source spans, one Lightcast skill ID per skill, priority score and tier | SMEs approve statements; employers validate; the client approves the skills map |
| 2 Design Blueprint | Courses (one per week by default), Modules, objectives, assessments, prerequisites; five coverage rules, prerequisite graph, seat-time map | ID and SME edit; the client approves the Blueprint |
| 3 Build | A Module outline (objective verbs mapped to skill verbs, screens, reading, practice), then one drafting job per Module or assessment, grounded in the approved source pack | Outline approval; five validation gates per asset; prototype, Sprint 1 and Sprint 2 reviews |
| 4 Assure quality | WCAG lint, readability, terminology, bias screen, grounding, Lightcast trace of the built text, 100-point release score | The client accepts the QA report |
| 5 Deliver | Numbered release, content package (HTML5, QTI 2.1, manifest), LTI 1.3 configuration, provenance log, tutor evaluation set | Launch sign-off |
| 6 Learn | AI tutor (grounded, Socratic, declines graded work); xAPI statements | Guardrails set at design time |
| 7 Measure | Completion at 100 and 150 percent of expected time, drop-off, item statistics, time on task, tutor topics | Monthly review |
| 8 Improve | Quarterly Lightcast refresh, event and data-threshold tickets with drafted responses | Routine changes under standing approval; material changes need a client approver |

## Product

- **Workspace:** Programs, My work, AI governance, and Admin (users, roles, workers).
- **Program sections, in workflow order:** Overview, Setup, Skills Studio, Design Studio, Development Studio, Quality and Release, Learner Experience, Insights, Improvement, Traceability, and Audit. Every page shows the next step and who owns it.
- **Live co-editing:** skills, competencies, the Blueprint, the Module outline and item banks are shared grids. Modules and performance tasks are shared documents with live cursors, comments, @mentions and AI assist from approved sources. Edits save automatically into the workflow records. Approved artifacts lock, and reopening one is recorded and sends it back to its gate.
- **Accounts and access:** there are 12 roles, and every action checks its permission on the server. Magic roles see every Program. Client accounts see only the Programs whose team lists them (Setup > Team > Account).
- **Traceability:** a 26-sheet workbook with no blank cells, a trace explorer that works in both directions, a credit evaluation packet, and generated deliverables as Word documents.

## Run it on a laptop

Double-click `Run Skills Content Studio.command` (Mac) or `run_local.bat` (Windows), or run `./run_local.sh`. Then open http://localhost:8000. The first visitor creates the Administrator. Copy `.env.example` to `.env` to add keys. Without keys, Lightcast and Claude run in a labeled mock mode.

## Deploy on Render

`render.yaml` defines the full setup:
- the web service
- five worker pools (skills, design, build, qa, learn)
- two cron jobs (housekeeping, quarterly Lightcast refresh)
- Postgres

`demo/render.yaml` runs everything in one web service.

1. In Render, choose New > Blueprint and pick this repository.
2. Put your keys in the `skills-engine-keys` environment group. Edit the keys in Render, not in `render.yaml`.
3. Sign in as `admin` with `APP_PASSWORD`, then create accounts in Admin.
4. To ship a new version, open each service and choose Manual Deploy > Deploy latest commit.

Database migrations run automatically when any service starts. An advisory lock serializes them on Postgres. A database from an earlier build is upgraded in place.

## Configuration

| Variable | Purpose |
|---|---|
| `APP_PASSWORD` | First Administrator sign-in (`admin`). Required in production. |
| `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` | Claude drafting, assist, tutor and ticket proposals. Empty means mock mode. |
| `LIGHTCAST_CLIENT_ID`, `LIGHTCAST_CLIENT_SECRET` | Lightcast Open Skills. Add `LIGHTCAST_LICENSED_PRODUCTS=true` for LOT, Job Postings Analytics and Career Pathways. |
| `PRODUCT_NAME`, `COMPANY_NAME` | Branding shown in the app and the documents. |
| `DEMO_FEATURES` | Shows the Administrator-only demo autopilot. Set it to `false` in production. |
| `ENVIRONMENT` | `production` (the default on Render) turns on secure cookies and disables first-run setup. |
| `SESSION_SECRET` | Optional fixed session-signing key. Otherwise one is generated and stored. |
| `LOG_FORMAT`, `LOG_LEVEL` | `json` on Render, `text` on a laptop. |
| `JOB_MAX_ATTEMPTS`, `LLM_TIMEOUT_SECONDS` | How many times a job is retried (with backoff), and the timeout for Claude calls. |

## Operations

- **Health checks:** `/healthz` reports the version and database reachability. Render uses it.
- **Logs:** each request gets one line with a request ID, which is echoed in the `X-Request-ID` header and shown on error pages. Workers log every job failure with its Program and job IDs.
- **Jobs:** each job is idempotent (it has a dedupe key). Failed jobs retry with exponential backoff, then show as failed in Admin and Audit, where they can be retried. Housekeeping requeues jobs left behind by a restarted worker. Workers finish their current job before exiting on deploy.
- **Security:**
  - Passwords are stored as salted PBKDF2 hashes.
  - Sessions are signed and expire after 12 hours. Changing a password, role or status ends every other session.
  - Repeated failed sign-ins are throttled.
  - Requests from other sites are refused: forms must come from the studio itself, and the co-editing connection checks where it was opened from.
  - Every response carries security headers (content security policy, frame denial, HSTS over HTTPS).
- **Scaling:** add instances to the build worker pool for more parallel drafting. Keep the web service at one instance, because each co-editing room lives in the web process and is saved to the database a few seconds after each change.

## Development

```
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
ruff check engine tests && ruff format --check engine tests
pytest                                      # SQLite
TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost/studio_test pytest   # Postgres
alembic revision --autogenerate -m "describe the change"   # after changing engine/db.py models
```

CI (`.github/workflows/ci.yml`) runs the linter and the tests on SQLite and Postgres. It also checks that the editor bundle rebuilds from its lock file. To change the editor, edit `engine/web/static/src/collab.js`, then run `npm ci && npm run build` in that folder.

## Code map

- `engine/orchestrator.py`: stages, gates and the ticket loop. It is idempotent and runs after every job and decision.
- `engine/queue.py`, `engine/worker.py`, `engine/cron.py`: the Postgres job queue (`SKIP LOCKED`), worker pools, scheduled jobs.
- `engine/stages/`: one module per stage. Also `sources.py` (ingest and grounding), `outline.py` (Module outline and weekly map), `edits.py` (grid saves, locks, version history), `studio.py` (drafts, comments, team), `spec.py` (Statement of Work, milestones, deliverables).
- `engine/quality.py`, `engine/governance.py`, `engine/docsgen.py`, `engine/exports.py`: sampling, accessibility record, reports, AI governance, generated documents, workbook and packages.
- `engine/auth.py`, `engine/rbac.py`, `engine/collab.py`: accounts and sessions, roles and permissions, the co-editing relay.
- `engine/web/app.py`: the app factory. `web/security.py` holds the middleware, `web/core.py` the shared helpers, and `web/routes/` has one router per product section.
- `engine/migrations/`: Alembic migrations. `tests/`: unit, security, co-editing, migration and end-to-end workflow tests.

The simulated learner cohort in Stage 6 stands in for the delivery platform's learning record store. It gives Measure and Improve real signals before live learners arrive, and every view that uses it says so.


## Showcase data

`python -m engine.demo_data` loads the sample Program, Cybersecurity Operations Foundations (5 Courses, about 50 learner hours over 10 weeks at 5 hours a week), and runs it end to end with live Lightcast skill IDs and live Claude drafting when both are configured. Gates are decided by sample reviewers named by role only, three employer panels validate every task, the QA sample is scored on the six criteria, a simulated cohort of 120 learners exercises release 1.0, the approved fixes ship as release 1.1 with a second cohort, the remaining tickets are decided, and the Lightcast refresh runs once. Completion follows the rule in the spec: every Module done, the summative passed at 80 percent or higher within 3 attempts, and the capstone submitted.

- `--mock` runs the same flow on the built-in templates (no API calls).
- `--status` lists every Program with its release and whether it is archived.
- `--archive 3 4` hides Programs from every list (nothing is deleted); `--unarchive 3` restores them.

Caption screenshots of this Program as a pre-award sample run (December 2026) with sample reviewers named by role and simulated learners.
