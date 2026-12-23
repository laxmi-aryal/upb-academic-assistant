# Architecture

UPB Academic Assistant is a bilingual (Portuguese/English) RAG chatbot split into an offline ingestion pipeline and a FastAPI backend.

```mermaid
flowchart LR
    A["UPB Websites & PDFs"] --> B["Crawler + Parsers"]
    B --> C["Chunker (800 / 120)"]
    C --> D["Gemini Embeddings (768d)"]
    D --> E[("PostgreSQL + pgvector")]
    U["Student (Flutter / Web)"] --> F["FastAPI (CORS + IP Rate Limit)"]
    F --> G["pgvector Cosine Search (<=>)"]
    E --> G
    G -->|"0 matches"| H["PT/EN Honest Fallback"]
    G -->|"score >= 0.62"| I["Grounded Prompt -> Gemini"]
    I --> U
    H --> U
```

## Main Parts

- **Ingestion (`upb_assistant.ingestion`):** Crawls public UPB HTML pages and linked PDFs in round-robin BFS order while respecting `robots.txt` and per-domain delays (with an optional Playwright `[browser]` extra for JS SPAs). Parsers strip nav/footer noise, read Wiki.js content and sidebar links, keep PDF page numbers, detect PT/EN language, and hash cleaned text (`SHA-256`) so re-indexing skips unchanged pages.
- **Database (`upb_assistant.db`):** PostgreSQL 16 + `pgvector` with two tables: `documents` (unique `url`, `title`, `source_type`, `language`, `content_hash`) and `chunks` (`document_id` FK with `ON DELETE CASCADE`, `chunk_index`, `content`, `page_number`, `embedding vector(768)`).
- **Retrieval & LLM (`retrieval`, `llm`):** Embeds questions with `gemini-embedding-001` (768 dims, L2-normalized), retrieves up to `top_k=5` chunks with cosine similarity `>= 0.62`, deduplicates citations by `(url, page_number)`, and calls `gemini-3.5-flash-lite` behind swappable `Protocol` interfaces (ready for Ollama).
- **Chat API (`upb_assistant.api`, `main.py`):** Exposes `GET /health`, `POST /api/v1/chat` (JSON), and `POST /api/v1/chat/stream` (JSON SSE events: `citations`, `delta`, `done`, `error`) with Pydantic input limits (`1-1000` chars), CORS allowlist, and a per-IP sliding-window rate limiter.
