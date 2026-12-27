# UPB Academic Assistant

Bilingual (Portuguese and English) RAG chatbot for students at Universidade Politécnica de Bragança (UPB). It searches indexed public UPB web pages and PDF regulations with `pgvector`, streams answers with clickable source links, and declines out-of-scope questions instead of making up facts.

- **Live Demo:** https://laxmi-aryal.github.io/upb-academic-assistant/
- **API Health:** https://upb-academic-assistant.onrender.com/health
- **Architecture:** [docs/architecture.md](docs/architecture.md)

> Note: The backend runs on Render's free tier and sleeps after 15 minutes of inactivity. The first question after idle takes ~30-50 seconds while the server wakes up; after that, replies stream normally.

## Screenshots

| Light Mode | Dark Mode |
| :---: | :---: |
| ![Light Mode](docs/screenshots/chat-light.png) | ![Dark Mode](docs/screenshots/chat-dark.png) |

## Tech Stack

- **Backend (Python 3.12, FastAPI, Pydantic):** Typed schemas, SSE streaming via `StreamingResponse`, and easy dependency overrides for offline tests (`124` Pytest tests).
- **Database (PostgreSQL 16 + `pgvector` on Docker locally, Neon in production):** Keeps document metadata and 768-dim vectors in one database with `ON DELETE CASCADE` and native `<=>` cosine search, without running a separate vector DB service. Neon sleeps when idle and wakes automatically (handled by SQLAlchemy `pool_pre_ping=True`).
- **AI (Google Gemini Free API):** Uses `gemini-3.5-flash-lite` and `gemini-embedding-001` behind swappable `Protocol` interfaces (`LLMProvider`, `EmbeddingProvider`), keeping the Docker container light enough for Render's 512 MB free tier.
- **Frontend (Flutter for Web & Android, Riverpod 3):** Single codebase with Fetch API SSE streaming on Web (`fetch_client`), Markdown rendering, clickable citation chips, Material 3 light/dark themes, and `20` unit/widget tests.
- **Deployment & CI/CD (Docker, Render, GitHub Pages, GitHub Actions):** Slim non-root Docker image on Render (Frankfurt, same region as Neon), automatic CI checks on PRs, and automatic Web deploys to GitHub Pages on `main`.

## Sources

The live v1 index contains ~74 public UPB pages and 3 PDF regulations crawled from:

- **Server-rendered HTML (`httpx`):** `estig.unipb.pt`, `esa.unipb.pt`, `ese.ipb.pt`, `essa.unipb.pt`, `bibliotecas.unipb.pt`, `wiki.unipb.pt`
- **React SPAs (optional Playwright `--use-browser` mode):** `unipb.pt`, `esact.unipb.pt`

## Evaluation

Measured with `python -m upb_assistant.retrieval.eval --show-misses` on `backend/evals/questions.json` (26 PT/EN UPB questions + 5 out-of-scope questions, `chunk_size=800`, `chunk_overlap=120`, `top_k=5`):

| Setting | Recall@5 | PT / EN | MRR | Out-of-Scope Rejection |
| :--- | :---: | :---: | :---: | :---: |
| Baseline (`min_similarity=0.45`) | 100.0% (26/26) | 13/13 · 13/13 | 0.923 | 0.0% (0/5) |
| Tuned (`min_similarity=0.62`) | 100.0% (26/26) | 13/13 · 13/13 | 0.923 | 100.0% (5/5) |

## Security Basics

- Per-IP sliding-window rate limiter using `CF-Connecting-IP` (falling back to rightmost `X-Forwarded-For`) with a bounded `OrderedDict` cap (`10,000` keys) so memory stays fixed.
- Pure ASGI `SecurityMiddleware` (SSE-safe) setting `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, and `Permissions-Policy`, plus a `16 KB` payload size cap (`413`).
- Explicit CORS allowlist (`expose_headers=["Retry-After"]`), `/docs` and `/openapi.json` disabled in production, generic `503` errors, non-root Docker user, and `http`/`https`/`mailto` scheme validation on clickable links in Flutter.

## Run Locally

### 1. Database & Environment
```bash
cp .env.example .env   # add your GEMINI_API_KEY
docker compose up -d
```

### 2. Backend & Ingestion
```bash
cd backend
python -m venv .venv
.venv\Scripts\pip install -e ".[dev]"
.venv\Scripts\python -m upb_assistant.db.init_db
.venv\Scripts\python -m upb_assistant.ingestion.cli --max-pages 50
.venv\Scripts\python -m upb_assistant.ingestion.index_cli
.venv\Scripts\uvicorn upb_assistant.main:app --reload
```

### 3. Flutter Web App
```bash
cd app
flutter pub get
flutter run -d chrome --web-port 8080
```

### 4. Tests & Linters
```bash
# Backend (124 tests)
cd backend && ruff check . && ruff format --check . && pytest -v

# Frontend (20 tests)
cd app && dart format --output=none --set-exit-if-changed lib test && flutter analyze && flutter test
```

## Planned for v2

- Curated student-life knowledge base (manual Markdown/PDF ingestion for SAS canteens, dorms, scholarships, student cards, course transfers, and exam links) + stripping repeated SPA navigation menus during parsing.
- Hybrid search (`pgvector` + PostgreSQL full-text search) and query rewriting for casual/follow-up student questions.
- Filter displayed source chips to only the sources actually cited in the answer.
- Local Ollama provider implementation (`LLMProvider` / `EmbeddingProvider` interfaces and config hook are already in place).

## License

© 2026 Laxmi Prasad Aryal. All rights reserved.
