# CampusFlow

A small academic platform that combines a **secure grade tracker** with a **notes-based AI study assistant**. Students track weighted marks per module and study from their own uploaded notes. Lecturers manage modules, assessments, official marks and announcements.

Built as a first-year software development project. The focus is on doing a small scope properly: authentication, permissions, validation and tests come first, then features.

## Features

**Academic**
- Student and lecturer roles with separate dashboards
- Modules, enrolment, assessments with due dates and weightings (total weighting can never exceed 100%)
- Lecturer-entered official marks, kept separate from private student practice marks
- Weighted averages, assessment progress, upcoming deadlines and at-risk module warnings
- Module announcements and in-app notifications

**Study assistant**
- Upload PDF, DOCX and TXT notes, optionally linked to a module
- Ask questions and get answers drawn only from your own notes, with citations (document, page or section, and the matching passage)
- A clear "not in your notes" reply when the notes don't support an answer, without calling the AI at all
- Summaries, revision notes, quizzes, flashcards and plain-language explanations built from your notes

## Tech stack

| Layer | Choice |
| --- | --- |
| API | Python 3.12, FastAPI, Pydantic |
| Data | SQLAlchemy 2, SQLite, Alembic migrations |
| Auth | Argon2id, server-tracked sessions, PyJWT |
| Documents | pypdf, python-docx, BM25 keyword retrieval |
| AI | Anthropic API behind a provider interface, with a built-in stand-in for tests |
| Front end | Plain HTML, CSS and JavaScript (no build step), mobile first |
| Quality | pytest, Ruff, GitHub Actions, jsdom browser smoke test, Docker |

## Architecture

```
Browser (static HTML/CSS/JS)
        |
FastAPI app  --  routers: auth, modules, documents, study, dashboard, notifications
        |
  +-----+---------------------+
  |                           |
SQLAlchemy / SQLite      File storage (uploads)
(users, sessions, modules,  (random names, per-user folders)
 marks, chunks, audit log)
        |
Retrieval (BM25 over the signed-in user's own chunks)
        |
LLMProvider interface --> AnthropicProvider | StubProvider
```

The AI provider sits behind a small interface, so retrieval, prompts and parsing are tested without any network calls, and swapping providers does not touch the rest of the app.

## Security design

| Area | What the app does |
| --- | --- |
| Passwords | Argon2id hashing, minimum length and complexity rules, timing equalised for unknown emails |
| Sessions | Short-lived access tokens tied to a server-side session, so logout revokes access immediately |
| Refresh tokens | Rotated on every use; reusing an old token revokes the whole session |
| Brute force | Account lockout after repeated failures, plus rate limiting on auth endpoints |
| Authorisation | Enforced on the backend for every request: role checks, module ownership and enrolment checks, and per-user document scoping |
| Object access | Other users' resources return 404, so IDs can't be probed |
| Uploads | Extension, content and size checks; PDFs with scripts or embedded files, DOCX macros, embedded objects and compression bombs are rejected; stored under random names |
| AI | Notes are treated as untrusted data inside delimiters, answers must cite passages, per-user daily request cap |
| Browser | Strict Content Security Policy, no `innerHTML` anywhere in the front end, anti-framing and no-sniff headers |
| Audit | Logins, lockouts, grade changes, uploads and AI requests are logged |
| Secrets | Read from the environment; the app refuses to start in production without a secret key |

## Testing

110 automated tests cover authentication, grade maths, document handling, retrieval, the AI provider layer and static serving. A dedicated suite tries to break the permission boundaries:

- one student reading another's notes, grades or notifications
- a student editing official marks
- a lecturer touching another lecturer's module
- guessing IDs on every route
- hostile uploads and prompt-injection text inside notes

```
pip install -r requirements-dev.txt
pytest
ruff check . && ruff format --check .
```

A browser-style smoke test (jsdom driving the real front end against a running server) lives in `e2e/`. It registers users, creates a module, enters marks, asks a question and checks that hostile text is rendered as text.

```
uvicorn app.main:app --port 8765 &
cd e2e && npm ci && npm test
```

GitHub Actions runs the backend checks, the smoke test and a Docker build on every push.

## Run it locally

```
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env
alembic upgrade head
uvicorn app.main:app --reload
```

Open http://localhost:8000 for the app and http://localhost:8000/docs for the interactive API documentation.

## AI configuration

The app runs on a built-in stand-in model until a key is set, so everything can be tried without one. To use Claude, set `ANTHROPIC_API_KEY` in `.env`. `AI_MODEL` and `AI_DAILY_LIMIT` are optional. The key is read from the environment only and never appears in the code.

## Docker and deployment

```
cp .env.example .env
docker compose up --build
```

`render.yaml` describes a free Render web service built from the Dockerfile. Set `ANTHROPIC_API_KEY` in the dashboard if you want real AI answers.

Note: free hosting has an ephemeral disk, so the SQLite database and uploads reset on redeploy. That is fine for a demo. A real deployment would use managed PostgreSQL and object storage.

## Configuration

| Variable | Purpose | Default |
| --- | --- | --- |
| `ENVIRONMENT` | `production` enforces a secret key | `development` |
| `SECRET_KEY` | Signs access tokens | random per start in development |
| `DATABASE_URL` | SQLAlchemy URL | `sqlite:///./campusflow.db` |
| `UPLOAD_DIR` | Where uploads are stored | `./uploads` |
| `ANTHROPIC_API_KEY` | Enables the real AI provider | empty |
| `AI_DAILY_LIMIT` | AI requests per user per day | 50 |
| `MAX_UPLOAD_BYTES` | Upload size limit | 5,000,000 |
| `MAX_FAILED_LOGINS` / `LOCKOUT_MINUTES` | Lockout policy | 5 / 15 |
| `AT_RISK_THRESHOLD` | Average below this flags a module | 50 |

See `.env.example` for the full list.

## API overview

| Area | Endpoints |
| --- | --- |
| Auth | `POST /auth/register`, `/auth/login`, `/auth/refresh`, `/auth/logout`, `GET /auth/me` |
| Modules | `POST/GET /modules`, `GET /modules/catalogue`, `POST /modules/{id}/enrol`, `GET /modules/{id}/students` |
| Assessments | `POST/GET /modules/{id}/assessments`, `PUT /assessments/{id}/grades/{student}`, `GET /assessments/{id}/grades`, `PUT/GET /assessments/{id}/practice` |
| Communication | `POST/GET /modules/{id}/announcements`, `GET /notifications`, `POST /notifications/{id}/read` |
| Dashboards | `GET /dashboard/student`, `GET /dashboard/lecturer` |
| Documents | `POST/GET /documents`, `GET/DELETE /documents/{id}`, `POST /documents/{id}/reindex` |
| Study | `POST /study/ask`, `/study/explain`, `/study/summary`, `/study/revision-notes`, `/study/quiz`, `/study/flashcards` |

## Known limitations

- Anyone can register as a lecturer, because email verification is not built yet.
- Scanned PDFs are not supported (no OCR); they are marked as failed.
- Retrieval is keyword based (BM25). It is reliable and testable, but it does not understand meaning the way embeddings do.
- The real Anthropic provider is covered by unit tests against a fake client, not by live calls in CI.

## Roadmap

1. Email verification and password reset
2. PostgreSQL and object storage for production
3. Embedding-based retrieval alongside keyword search
4. Playwright browser tests in a real browser
5. Assignment submission and lecturer feedback
6. Backups and study reminders

## Project layout

```
app/            FastAPI application (routers, models, security, documents, ai)
app/static/     Front end (index.html, styles.css, app.js)
migrations/     Alembic migrations
tests/          pytest suite
e2e/            jsdom browser smoke test
```
