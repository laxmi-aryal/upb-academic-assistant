# Architecture

UPB Academic Assistant is a bilingual (Portuguese and English) RAG app split into an offline ingestion CLI, a Dockerized FastAPI backend, a Neon PostgreSQL (`pgvector`) database, and a Flutter (Web and Android) client.

```mermaid
flowchart LR
    A["UPB Websites & PDFs"] --> B["Crawler + Parsers"]
    B --> C["Chunker (800 / 120)"]
    C --> D["Gemini Embeddings (768d)"]
    D --> E[("Neon PostgreSQL + pgvector")]
    U["Student (Flutter Web / Android)"] -->|"HTTPS + SSE"| F["FastAPI on Render (Docker + Security + Rate Limit)"]
    F --> G["pgvector Cosine Search (<=>)"]
    E --> G
    G -->|"0 matches"| H["PT/EN Honest Fallback"]
    G -->|"score >= 0.62"| I["Grounded Prompt -> Gemini SSE"]
    I --> U
    H --> U
```

## Main Parts

- **Ingestion (`upb_assistant.ingestion`):** Crawls public UPB HTML pages and linked PDFs in round-robin BFS order while respecting `robots.txt` and per-domain delays, with an optional Playwright `[browser]` extra for React SPAs (`unipb.pt`, `esact.unipb.pt`). Parsers strip nav/footer tags, read Wiki.js content and sidebar links, keep 1-based PDF page numbers, detect PT/EN language, and hash cleaned text (`SHA-256`) so re-indexing skips unchanged pages.
- **Database (`upb_assistant.db`):** PostgreSQL 16 + `pgvector` (Docker locally, Neon in production) with `documents` (`url`, `title`, `source_type`, `language`, `content_hash`) and `chunks` (`document_id` FK with `ON DELETE CASCADE`, `chunk_index`, `content`, `page_number`, `embedding vector(768)`).
- **Retrieval & LLM (`upb_assistant.retrieval`, `upb_assistant.llm`):** Embeds queries with `gemini-embedding-001` (768 dims, L2-normalized), retrieves up to `top_k=5` chunks with cosine similarity `>= 0.62`, deduplicates and disambiguates citations, matches PT/EN reply language, and streams answers from `gemini-3.5-flash-lite` behind swappable `Protocol` interfaces.
- **Chat API & Security (`upb_assistant.api`, `main.py`):** Exposes `GET /health`, `POST /api/v1/chat`, and `POST /api/v1/chat/stream` (JSON SSE events: `citations`, `delta`, `done`, `error`) with Pydantic input limits (`1-1000` chars), explicit CORS allowlist, spoof-resistant bounded-LRU rate limiting, pure ASGI security headers + `16 KB` body cap, and hidden OpenAPI docs in production.
- **Flutter App (`app/lib/core/`, `app/lib/features/chat/`):** Riverpod 3 controllers (`ChatController`, `ThemeModeController`), conditional HTTP client factory (`fetch_client` on Web for live SSE, `http.Client` on Android), Markdown rendering, clickable `[index]` citation cards with scheme filtering, PT/EN starter prompts, and Material 3 light/dark themes.
