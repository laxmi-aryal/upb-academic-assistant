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

## License

© 2026 Laxmi Prasad Aryal. All rights reserved.