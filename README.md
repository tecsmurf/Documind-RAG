# neurodocs — AI study buddy (built on DocuMind RAG)

Students upload their notes as **PDF or Word (.docx)** files and ask questions. neurodocs answers in **3–4 sentences, only from those files**, and ends every answer with its source:

```
Auxin collects on the shaded side of the shoot and makes those cells grow faster, so the shoot bends towards the light [1].

Source: Chapter3.docx, section 'Plant Hormones'
```

If the answer is not in the uploaded materials it says exactly **"I couldn't find this in your uploaded materials."** instead of answering from general knowledge.

### How it works

| Step | What happens | Code |
|---|---|---|
| Upload | PDF (PDFium → pypdf) and Word .docx (python-docx). TXT/MD still work. Old `.doc` is refused with a "save as .docx" hint. | `services/document_service.py`, `services/docx_service.py` |
| Chunk | PDF chunks never cross a page; Word chunks never cross a section, and start with their heading path (`Chapter 3 › Photosynthesis`) to help retrieval. | same |
| Citation metadata | Every chunk stores `{filename, page}` (PDF) or `{filename, section, heading_path, paragraph_start, paragraph_end}` (Word) plus a ready-made `citation` label. Word files without headings are cited by paragraph number (`para. 4`). | `services/citations.py`, `services/ingestion_service.py` |
| Retrieve | Gemini `gemini-embedding-001` + pgvector cosine top-K (`TOP_K`, default 5), always filtered to the signed-in student's own ready documents in the same SQL statement. | `services/retrieval_service.py` |
| Refusal gate | Passages with similarity below `MIN_RELEVANCE_SCORE` (default **0.55**) are dropped. If none are left, the not-found reply is returned and the LLM is never called. | `retrieval_service.filter_relevant` |
| Answer | The LLM gets only the surviving passages, numbered, and must answer in ≤ 3–4 sentences with `[n]` markers, or reply with exactly the not-found sentence. | `services/chat_service.py` (`SYSTEM_PROMPT`) |
| Sources | The model only picks *which* passages it used. The `Source: …` lines are built in code from stored metadata, so a page or section can never be made up. Invalid markers and any `Source:` line the model writes itself are removed. | `chat_service.finalize_answer` |
| LLM | One function, `llm.generate_answer(system_prompt, messages)`. `LLM_PROVIDER` picks the adapter (Gemini built in); add another vendor by registering one adapter. | `services/llm.py` |

**Why two grounding layers.** The similarity gate cheaply refuses questions that are clearly off-topic ("Who won the World Cup?") without spending an LLM call. Near-misses (a biology question your biology notes do not cover) can still score above any sensible threshold, so the prompt rule and `finalize_answer` catch those: a reply with no valid citation that says it could not find the answer is normalised to the exact not-found sentence. **0.55** was chosen to keep recall high for real questions on `gemini-embedding-001` (off-topic questions usually score well below it, matching passages above it); it is an environment variable so it can be tuned per deployment. Run the live evaluation below to see the actual top similarity of every test question.

### Evaluation (10 questions: 7 answerable, 3 not)

`backend/tests/eval/` holds 1 PDF and 1 .docx of study notes, `questions.json` with the expected page/section for each question, and `test_study_set.py`, which uploads both files through the API, asks all 10 questions and checks: the right file + page/section is cited and appears in the `Source:` line (and the answer is ≤ 4 sentences) for the 7; exactly the not-found reply with no sources for the 3. It writes a results table to `tests/eval/results/latest-<mode>.md`.

```bash
cd backend
pytest tests/eval -s                                        # offline: real pipeline, deterministic Gemini stand-ins
RUN_LIVE_EVAL=1 GOOGLE_API_KEY=... pytest tests/eval -s     # live: real Gemini embeddings + chat model
```

To use your own notes: replace the files in `tests/eval/fixtures/` and edit `questions.json`. `python -m tests.eval.build_fixtures` regenerates the placeholder notes.

---

Original DocuMind architecture:

```
React 19 + Vite (Vercel) ──REST + SSE──► FastAPI (Render, Docker)
                                           ├── /api/auth       JWT, bcrypt, token-bucket login limits
                                           ├── /api/documents  validate → extract → chunk → embed (background)
                                           ├── /api/chat       user-scoped pgvector search → Gemini → SSE
                                           └── /api/health     liveness + /health/ready
                                                  │
                         PostgreSQL + pgvector (Neon) · Google Gemini (google-genai, server-side only)
```

- LLM: `gemini-3.5-flash-lite` with fallbacks `gemini-3.6-flash`, `gemini-2.5-flash` (`GEMINI_MODEL`, `GEMINI_FALLBACK_MODELS`). `gemini-2.0-flash` was shut down by Google on 2026-06-01.
- PDF text: PDFium (`pypdfium2`), with `pypdf` as fallback
- Embeddings: `gemini-embedding-001`, 3072 dimensions, paced to stay under the free-tier per-minute quota (`EMBEDDING_REQUESTS_PER_MINUTE`, `EMBEDDING_TOKENS_PER_MINUTE`); 429s are waited out instead of failing the upload
- Schema: Alembic migrations in `backend/migrations` (run automatically by the container; never drops data)

## Run locally

```bash
cp .env.example .env            # set GOOGLE_API_KEY (and a SECRET_KEY)
docker compose up --build       # db :5432, api :8000, web :5173
```

Without Docker: Postgres 16 with pgvector, then

```bash
cd backend && pip install -r requirements-dev.txt
alembic upgrade head && uvicorn app.main:app --reload
cd frontend && npm ci && npm run dev
```

## Tests

```bash
# backend: real Postgres+pgvector test DB (name must end in _test), Gemini faked
createdb documind_test && cd backend && pytest
# frontend unit tests
cd frontend && npm test
# browser E2E: backend with fake Gemini + production build
cd backend && DATABASE_URL=.../documind_e2e alembic upgrade head && E2E_PORT=8010 python -m tests.e2e_server
cd frontend && VITE_API_URL=http://localhost:8010 npm run build && npx vite preview --port 4173 & npm run test:e2e
```

## Production configuration

Render (backend) — required:

| Variable | Value |
|---|---|
| `DATABASE_URL` | Neon URL (`?sslmode=require` is fine) |
| `SECRET_KEY` | ≥32 random chars: `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `GOOGLE_API_KEY` | Gemini key |
| `ALLOWED_ORIGINS` | exact frontend origin(s), e.g. `https://your-app.vercel.app` |
| `DEBUG` | `false` (or unset) |

On Render the app defaults to `ENVIRONMENT=production` and refuses to start if any of these are unsafe or missing. Optional: `MIN_RELEVANCE_SCORE` (refusal gate, default 0.55), `LLM_PROVIDER` (default `gemini`), `REDIS_URL` (required only if `WEB_CONCURRENCY` > 1), `MAX_FILE_SIZE_MB` (default 10), `GEMINI_MODEL`, `GEMINI_FALLBACK_MODELS`, `EMBEDDING_REQUESTS_PER_MINUTE`, `EMBEDDING_TOKENS_PER_MINUTE`.

**If `GEMINI_MODEL=gemini-2.0-flash` is set on Render, delete it** (that model no longer exists, so every chat answer fails).

### Password reset email

"Forgot password?" emails a single-use link that expires after 30 minutes. Pick one sender on Render:

| Variable | Resend (simplest) | SMTP (Gmail app password, Brevo, Mailgun, SES…) |
|---|---|---|
| `EMAIL_PROVIDER` | `resend` | `smtp` |
| `EMAIL_FROM` | `neurodocs <no-reply@your-verified-domain>` | an address your SMTP account may send from |
| `RESEND_API_KEY` | from resend.com → API Keys | |
| `SMTP_HOST` / `SMTP_PORT` | | e.g. `smtp.gmail.com` / `587` |
| `SMTP_USERNAME` / `SMTP_PASSWORD` | | account / app password |
| `SMTP_SECURITY` | | `starttls` (587) or `ssl` (465) |

Optional: `FRONTEND_URL` (where links point; defaults to the first `ALLOWED_ORIGINS` entry), `PASSWORD_RESET_TOKEN_MINUTES` (default 30). Without a sender the app still starts, logs a warning, and simply sends no reset emails. Locally (development) the email, link included, is printed to the backend log.

Vercel (frontend): `VITE_API_URL=https://<your-render-service>.onrender.com`, then **redeploy** (Vite bakes it in at build time). If the backend URL changes, also update `connect-src` in `frontend/vercel.json`.

## API

| Method | Endpoint | Purpose |
|---|---|---|
| POST | /api/auth/register | Register (returns token) |
| POST | /api/auth/login | Login (form: username=email, password) |
| GET | /api/auth/me | Current user |
| POST | /api/auth/logout | Revoke all of the user's tokens |
| POST | /api/auth/forgot-password | Email a reset link (same 202 answer for every email) |
| POST | /api/auth/reset-password | Set a new password from a link; signs out every session |
| POST | /api/documents/upload | Validate and queue a document |
| GET | /api/documents | List documents (status, stage, chunks, pages) |
| GET | /api/documents/{id} | One document |
| GET | /api/documents/{id}/chunks/{chunk_id} | Passage behind a citation |
| DELETE | /api/documents/{id} | Delete document and chunks |
| POST/GET | /api/chat/conversations | Create / list conversations |
| GET | /api/chat/conversations/{id}/messages | Messages (with status) |
| DELETE | /api/chat/conversations/{id} | Delete conversation |
| POST | /api/chat/conversations/{id}/stream | Ask (SSE) |
| POST | /api/chat/conversations/{id}/ask | Ask (JSON) |
| GET | /api/health, /api/health/ready | Liveness / readiness |
