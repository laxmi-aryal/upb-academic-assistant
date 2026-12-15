import math
from collections.abc import Iterator, Sequence

import pytest
from sqlalchemy import create_engine
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from upb_assistant.config import get_settings
from upb_assistant.db.init_db import init_db
from upb_assistant.db.models import Chunk, Document
from upb_assistant.ingestion.crawler import CrawledDocument
from upb_assistant.ingestion.indexer import index_documents
from upb_assistant.ingestion.pdf_parser import PdfPage
from upb_assistant.retrieval import (
    build_pgvector_search_query,
    cosine_similarity,
    retrieve_chunks,
    search_by_vector,
)
from upb_assistant.retrieval import cli as retrieval_cli


class BilingualTopicEmbedder:
    """Deterministic embedder mapping PT/EN keywords for the same topic to the same vector."""

    def __init__(self, dims: int | None = None) -> None:
        self._dims = dims or get_settings().embedding_dimensions

    @property
    def dimensions(self) -> int:
        return self._dims

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._encode(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._encode(text)

    def _encode(self, text: str) -> list[float]:
        lowered = text.lower()
        vec = [0.0] * self._dims
        if any(word in lowered for word in ("propinas", "tuition", "fees", "pagamento")):
            vec[0] = 1.0
        elif any(word in lowered for word in ("mfa", "autenticação", "password", "conta")):
            vec[1] = 1.0
        elif any(word in lowered for word in ("biblioteca", "library", "livros", "books")):
            vec[2] = 1.0
        elif any(word in lowered for word in ("horário", "estudo")):
            vec[3] = 1.0
        else:
            vec[4] = 1.0
        return vec


def _unit_vec(x: float, y: float, dims: int) -> list[float]:
    norm = math.sqrt(x * x + y * y)
    return [x / norm, y / norm] + [0.0] * (dims - 2)


@pytest.fixture
def db_session() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")
    init_db(engine)
    try:
        with Session(engine) as session:
            yield session
    finally:
        engine.dispose()


@pytest.fixture
def seeded_session(db_session: Session) -> Session:
    docs = [
        CrawledDocument(
            url="https://estig.unipb.pt/propinas",
            title="Propinas e Pagamentos",
            source_type="html",
            language="pt",
            content_hash="hash-propinas",
            text="Informações sobre pagamento de propinas na UPB.",
        ),
        CrawledDocument(
            url="https://wiki.unipb.pt/en/mfa",
            title="Multi-Factor Authentication (MFA)",
            source_type="html",
            language="en",
            content_hash="hash-mfa",
            text="Set up MFA and account password security for UPB services.",
        ),
        CrawledDocument(
            url="https://bibliotecas.unipb.pt/guia.pdf",
            title="Guia da Biblioteca",
            source_type="pdf",
            language="pt",
            content_hash="hash-bib",
            text="Guia geral\n\nEmpréstimo de livros",
            pages=[
                PdfPage(page_number=1, text="Horário geral de estudo."),
                PdfPage(page_number=2, text="Regras para requisição de livros na biblioteca."),
            ],
        ),
    ]
    index_documents(db_session, docs, BilingualTopicEmbedder())
    return db_session


def test_cosine_similarity_math_and_validation() -> None:
    assert cosine_similarity([1.0, 0.0], [1.0, 0.0]) == pytest.approx(1.0)
    assert cosine_similarity([1.0, 0.0], [0.0, 1.0]) == pytest.approx(0.0)
    assert cosine_similarity([1.0, 0.0], [-1.0, 0.0]) == pytest.approx(-1.0)
    assert cosine_similarity([0.0, 0.0], [1.0, 0.0]) == pytest.approx(0.0)

    with pytest.raises(ValueError):
        cosine_similarity([], [])
    with pytest.raises(ValueError):
        cosine_similarity([1.0, 0.0], [1.0])


def test_build_pgvector_search_query_compiles_cosine_distance_sql() -> None:
    dims = get_settings().embedding_dimensions
    stmt = build_pgvector_search_query(
        [1.0] + [0.0] * (dims - 1),
        top_k=4,
        min_similarity=0.5,
        language="pt",
    )
    compiled = str(stmt.compile(dialect=postgresql.dialect()))

    assert "chunks.embedding <=>" in compiled
    assert "JOIN documents ON chunks.document_id = documents.id" in compiled
    assert "documents.language =" in compiled
    assert "ORDER BY distance ASC" in compiled
    assert "LIMIT" in compiled


def test_retrieve_chunks_matches_bilingual_pt_and_en_queries(
    seeded_session: Session,
) -> None:
    embedder = BilingualTopicEmbedder()

    en_to_pt = retrieve_chunks(seeded_session, "How do I pay tuition fees?", embedder)
    assert len(en_to_pt) == 1
    assert en_to_pt[0].document_url == "https://estig.unipb.pt/propinas"
    assert en_to_pt[0].language == "pt"
    assert en_to_pt[0].score == pytest.approx(1.0)

    pt_to_en = retrieve_chunks(
        seeded_session,
        "Como ativar a autenticação MFA na minha conta?",
        embedder,
    )
    assert len(pt_to_en) == 1
    assert pt_to_en[0].document_url == "https://wiki.unipb.pt/en/mfa"
    assert pt_to_en[0].language == "en"

    pdf_results = retrieve_chunks(seeded_session, "How do I borrow library books?", embedder)
    assert len(pdf_results) == 1
    assert pdf_results[0].source_type == "pdf"
    assert pdf_results[0].page_number == 2


def test_retrieve_chunks_filters_out_of_scope_queries(seeded_session: Session) -> None:
    embedder = BilingualTopicEmbedder()

    results = retrieve_chunks(
        seeded_session,
        "Who won the 2022 football World Cup?",
        embedder,
        min_similarity=0.45,
    )
    assert results == []


def test_search_by_vector_respects_top_k_ordering_and_language_filter(
    db_session: Session,
) -> None:
    dims = get_settings().embedding_dimensions
    doc_pt = Document(
        url="https://estig.unipb.pt/pt",
        title="Doc PT",
        source_type="html",
        language="pt",
        content_hash="h1",
    )
    doc_en = Document(
        url="https://estig.unipb.pt/en",
        title="Doc EN",
        source_type="html",
        language="en",
        content_hash="h2",
    )
    db_session.add_all([doc_pt, doc_en])
    db_session.flush()

    db_session.add_all(
        [
            Chunk(
                document_id=doc_pt.id,
                chunk_index=0,
                content="Best match PT",
                embedding=_unit_vec(0.95, 0.31, dims),
            ),
            Chunk(
                document_id=doc_en.id,
                chunk_index=0,
                content="Second match EN",
                embedding=_unit_vec(0.80, 0.60, dims),
            ),
            Chunk(
                document_id=doc_pt.id,
                chunk_index=1,
                content="Third match PT",
                embedding=_unit_vec(0.60, 0.80, dims),
            ),
            Chunk(
                document_id=doc_pt.id,
                chunk_index=2,
                content="Below threshold",
                embedding=_unit_vec(0.10, 0.99, dims),
            ),
        ]
    )
    db_session.commit()

    query_vec = [1.0] + [0.0] * (dims - 1)
    top_two = search_by_vector(db_session, query_vec, top_k=2, min_similarity=0.5)
    assert [item.content for item in top_two] == ["Best match PT", "Second match EN"]
    assert top_two[0].score > top_two[1].score

    en_only = search_by_vector(db_session, query_vec, top_k=5, min_similarity=0.5, language="en")
    assert [item.content for item in en_only] == ["Second match EN"]


def test_retrieval_validates_bad_parameters(db_session: Session) -> None:
    embedder = BilingualTopicEmbedder()
    with pytest.raises(ValueError, match="Query"):
        retrieve_chunks(db_session, "   ", embedder)
    with pytest.raises(ValueError, match="top_k"):
        search_by_vector(db_session, [1.0, 0.0], top_k=0)
    with pytest.raises(ValueError, match="min_similarity"):
        search_by_vector(db_session, [1.0, 0.0], min_similarity=1.5)
    with pytest.raises(ValueError, match="query_vector"):
        search_by_vector(db_session, [])


def test_retrieval_cli_prints_matches_and_handles_empty_or_bad_args(
    seeded_session: Session,
    capsys: pytest.CaptureFixture[str],
) -> None:
    embedder = BilingualTopicEmbedder()

    code = retrieval_cli.main(
        ["How do I pay tuition fees?", "--top-k", "3"],
        session=seeded_session,
        embedder=embedder,
    )
    assert code == 0
    output = capsys.readouterr().out
    assert "Propinas e Pagamentos" in output
    assert "https://estig.unipb.pt/propinas" in output
    assert "[1.000]" in output

    code_empty = retrieval_cli.main(
        ["Who won the World Cup?"],
        session=seeded_session,
        embedder=embedder,
    )
    assert code_empty == 0
    assert "No matching chunks found" in capsys.readouterr().out

    with pytest.raises(SystemExit) as exc_top_k:
        retrieval_cli.main(["tuition", "--top-k", "0"])
    assert exc_top_k.value.code == 2

    with pytest.raises(SystemExit) as exc_sim:
        retrieval_cli.main(["tuition", "--min-similarity", "2.0"])
    assert exc_sim.value.code == 2
