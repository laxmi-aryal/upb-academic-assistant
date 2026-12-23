# UPB Academic Assistant

Educational chatbot for students at Universidade Politécnica de Bragança (UPB). It answers questions in Portuguese and English using publicly available university web pages and PDF regulations, returning source links with each answer.

## Stack

- **Backend:** Python, FastAPI, Pydantic
- **Database:** PostgreSQL + `pgvector` (Docker Compose)
- **LLM & Embeddings:** Google Gemini API (with local Ollama option)
- **Frontend:** Flutter (Android & Web)
- **Testing & Lint:** Pytest, Ruff, GitHub Actions

## Sources

Public UPB websites used as data sources:

- https://unipb.pt/ (UPB main site)
- https://estig.unipb.pt/ (ESTiG)
- https://esa.unipb.pt/ (ESA)
- https://ese.ipb.pt/ (ESE)
- https://essa.unipb.pt/ (ESSa)
- https://esact.unipb.pt/ (EsACT)
- https://bibliotecas.unipb.pt/ (Libraries)
- https://wiki.unipb.pt/ (IT & services wiki)

## Plan

- Project setup, Docker (`pgvector`), and CI
- Web crawler and PDF extractor for public UPB pages
- Text chunking, embeddings, and RAG chat endpoint
- Evaluation script with Portuguese and English test questions
- Flutter chat UI

## Evaluation

Measured with `python -m upb_assistant.retrieval.eval --show-misses` on `backend/evals/questions.json` (26 PT/EN UPB questions + 5 out-of-scope questions, `chunk_size=800`, `chunk_overlap=120`, `top_k=5`):

| Setting | Recall@5 | PT / EN | MRR | Out-of-Scope Rejection |
| :--- | :---: | :---: | :---: | :---: |
| Baseline (`min_similarity=0.45`) | 100.0% (26/26) | 13/13 · 13/13 | 0.923 | 0.0% (0/5) |
| Tuned (`min_similarity=0.62`) | 100.0% (26/26) | 13/13 · 13/13 | 0.923 | 100.0% (5/5) |

## Architecture

See [docs/architecture.md](docs/architecture.md).

## License

© 2026 Laxmi Prasad Aryal. All rights reserved.