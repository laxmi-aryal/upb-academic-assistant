from collections.abc import Iterator, Sequence
from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from upb_assistant.config import get_settings
from upb_assistant.db.init_db import init_db
from upb_assistant.db.models import Chunk, Document
from upb_assistant.embeddings import EmbeddingError
from upb_assistant.ingestion import index_cli
from upb_assistant.ingestion.crawler import CrawledDocument, save_documents_jsonl
from upb_assistant.ingestion.indexer import MAX_TITLE_LENGTH, index_document, index_documents
from upb_assistant.ingestion.pdf_parser import PdfPage


class FakeEmbedder:
    def __init__(self, dims: int | None = None) -> None:
        self._dims = dims or get_settings().embedding_dimensions
        self.calls: list[list[str]] = []

    @property
    def dimensions(self) -> int:
        return self._dims

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        batch = list(texts)
        self.calls.append(batch)
        return [self._make_vector(text) for text in batch]

    def embed_query(self, text: str) -> list[float]:
        return self._make_vector(text)

    def _make_vector(self, text: str) -> list[float]:
        marker = float((len(text) % 10) + 1) / 10.0
        return [marker] + [0.0] * (self._dims - 1)


class FailingEmbedder(FakeEmbedder):
    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        raise EmbeddingError("Simulated Gemini outage")


@pytest.fixture
def db_session() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")
    init_db(engine)
    try:
        with Session(engine) as session:
            yield session
    finally:
        engine.dispose()


def test_index_documents_inserts_html_and_pdf_with_page_numbers(db_session: Session) -> None:
    html_doc = CrawledDocument(
        url="https://estig.unipb.pt/sobre",
        title="Sobre a ESTiG",
        source_type="html",
        language="pt",
        content_hash="hash-html-1",
        text="A ESTiG oferece licenciaturas e mestrados em engenharia.",
    )
    pdf_doc = CrawledDocument(
        url="https://estig.unipb.pt/regulamento.pdf",
        title="Regulamento",
        source_type="pdf",
        language="pt",
        content_hash="hash-pdf-1",
        text="Pagina 1\n\nPagina 2",
        pages=[
            PdfPage(page_number=1, text="Regras de avaliação da página um."),
            PdfPage(page_number=2, text="Regras de inscrição da página dois."),
        ],
    )
    embedder = FakeEmbedder()

    stats = index_documents(db_session, [html_doc, pdf_doc], embedder)

    assert stats.inserted == 2
    assert stats.updated == 0
    assert stats.skipped == 0
    assert stats.chunks_indexed == 3
    assert len(embedder.calls) == 2

    saved_docs = list(db_session.scalars(select(Document).order_by(Document.id)))
    assert [doc.url for doc in saved_docs] == [html_doc.url, pdf_doc.url]

    html_chunks = list(
        db_session.scalars(
            select(Chunk).where(Chunk.document_id == saved_docs[0].id).order_by(Chunk.chunk_index)
        )
    )
    assert len(html_chunks) == 1
    assert html_chunks[0].page_number is None
    assert len(html_chunks[0].embedding) == embedder.dimensions

    pdf_chunks = list(
        db_session.scalars(
            select(Chunk).where(Chunk.document_id == saved_docs[1].id).order_by(Chunk.chunk_index)
        )
    )
    assert [chunk.chunk_index for chunk in pdf_chunks] == [0, 1]
    assert [chunk.page_number for chunk in pdf_chunks] == [1, 2]


def test_index_documents_skips_unchanged_hash_without_embedding(db_session: Session) -> None:
    doc = CrawledDocument(
        url="https://wiki.unipb.pt/mfa",
        title="MFA",
        source_type="html",
        language="en",
        content_hash="same-hash",
        text="Enable multi-factor authentication in your UPB account.",
    )
    embedder = FakeEmbedder()

    first = index_documents(db_session, [doc], embedder)
    second = index_documents(db_session, [doc], embedder)

    assert first.inserted == 1
    assert first.chunks_indexed == 1
    assert second.inserted == 0
    assert second.updated == 0
    assert second.skipped == 1
    assert second.chunks_indexed == 0
    assert len(embedder.calls) == 1


def test_index_documents_updates_changed_document_and_replaces_chunks(
    db_session: Session,
) -> None:
    doc_v1 = CrawledDocument(
        url="https://estig.unipb.pt/propinas",
        title="Propinas 2025",
        source_type="html",
        language="pt",
        content_hash="hash-v1",
        text="Primeiro parágrafo com informação antiga.\n\nSegundo parágrafo antigo.",
    )
    doc_v2 = CrawledDocument(
        url="https://estig.unipb.pt/propinas",
        title="Propinas 2026",
        source_type="html",
        language="pt",
        content_hash="hash-v2",
        text="Informação atualizada sobre propinas.",
    )
    embedder = FakeEmbedder()

    first = index_documents(db_session, [doc_v1], embedder, chunk_size=45, chunk_overlap=5)
    assert first.inserted == 1
    assert first.chunks_indexed == 2

    second = index_documents(db_session, [doc_v2], embedder, chunk_size=100, chunk_overlap=10)
    assert second.inserted == 0
    assert second.updated == 1
    assert second.chunks_indexed == 1

    docs = list(db_session.scalars(select(Document)))
    assert len(docs) == 1
    assert docs[0].title == "Propinas 2026"
    assert docs[0].content_hash == "hash-v2"

    chunks = list(db_session.scalars(select(Chunk).order_by(Chunk.chunk_index)))
    assert len(chunks) == 1
    assert chunks[0].chunk_index == 0
    assert chunks[0].content == "Informação atualizada sobre propinas."


def test_index_document_keeps_existing_data_when_embedder_fails(db_session: Session) -> None:
    doc_v1 = CrawledDocument(
        url="https://esa.unipb.pt/cursos",
        title="Cursos ESA",
        source_type="html",
        language="pt",
        content_hash="hash-v1",
        text="Texto original da ESA.",
    )
    doc_v2 = CrawledDocument(
        url="https://esa.unipb.pt/cursos",
        title="Cursos ESA Atualizado",
        source_type="html",
        language="pt",
        content_hash="hash-v2",
        text="Novo texto da ESA.",
    )

    index_document(db_session, doc_v1, FakeEmbedder())

    with pytest.raises(EmbeddingError, match="Simulated Gemini outage"):
        index_document(db_session, doc_v2, FailingEmbedder())

    saved_doc = db_session.scalar(select(Document).where(Document.url == doc_v1.url))
    assert saved_doc is not None
    assert saved_doc.content_hash == "hash-v1"
    saved_chunks = list(db_session.scalars(select(Chunk)))
    assert len(saved_chunks) == 1
    assert saved_chunks[0].content == "Texto original da ESA."


def test_index_document_skips_empty_text_and_truncates_title(db_session: Session) -> None:
    empty_doc = CrawledDocument(
        url="https://ese.ipb.pt/empty",
        title="Empty",
        source_type="html",
        language="pt",
        content_hash="hash-empty",
        text="   \n\t  ",
    )
    embedder = FakeEmbedder()
    action, count = index_document(db_session, empty_doc, embedder)
    assert action == "skipped"
    assert count == 0
    assert embedder.calls == []
    assert list(db_session.scalars(select(Document))) == []

    long_title_doc = CrawledDocument(
        url="https://ese.ipb.pt/long-title",
        title="A" * 600,
        source_type="html",
        language="pt",
        content_hash="hash-long",
        text="Conteúdo válido.",
    )
    action, count = index_document(db_session, long_title_doc, embedder)
    assert action == "inserted"
    assert count == 1
    saved = db_session.scalar(select(Document).where(Document.url == long_title_doc.url))
    assert saved is not None
    assert len(saved.title) == MAX_TITLE_LENGTH


def test_index_cli_indexes_jsonl_idempotently(
    db_session: Session,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    jsonl_path = tmp_path / "documents.jsonl"
    docs = [
        CrawledDocument(
            url="https://estig.unipb.pt/a",
            title="Page A",
            source_type="html",
            language="pt",
            content_hash="hash-a",
            text="Texto da página A.",
        ),
        CrawledDocument(
            url="https://estig.unipb.pt/b",
            title="Page B",
            source_type="html",
            language="en",
            content_hash="hash-b",
            text="Text from page B.",
        ),
    ]
    save_documents_jsonl(docs, jsonl_path)
    embedder = FakeEmbedder()

    exit_code = index_cli.main(
        ["--input", str(jsonl_path), "--chunk-size", "100", "--chunk-overlap", "20"],
        session=db_session,
        embedder=embedder,
    )
    assert exit_code == 0
    out_first = capsys.readouterr().out
    assert "2 inserted, 0 updated, 0 skipped (2 chunks indexed)" in out_first

    exit_code_2 = index_cli.main(
        ["--input", str(jsonl_path)],
        session=db_session,
        embedder=embedder,
    )
    assert exit_code_2 == 0
    out_second = capsys.readouterr().out
    assert "0 inserted, 0 updated, 2 skipped (0 chunks indexed)" in out_second


def test_index_cli_rejects_invalid_args(tmp_path: Path) -> None:
    missing = tmp_path / "does_not_exist.jsonl"
    with pytest.raises(SystemExit) as exc_missing:
        index_cli.main(["--input", str(missing)])
    assert exc_missing.value.code == 2

    existing = tmp_path / "empty.jsonl"
    existing.write_text("", encoding="utf-8")
    with pytest.raises(SystemExit) as exc_overlap:
        index_cli.main(["--input", str(existing), "--chunk-size", "50", "--chunk-overlap", "50"])
    assert exc_overlap.value.code == 2
