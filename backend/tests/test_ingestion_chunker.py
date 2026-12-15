from pathlib import Path

import pytest

from upb_assistant.ingestion.chunker import (
    chunk_document,
    chunk_documents,
    split_text,
)
from upb_assistant.ingestion.crawler import (
    CrawledDocument,
    load_documents_jsonl,
    save_documents_jsonl,
)
from upb_assistant.ingestion.pdf_parser import PdfPage


@pytest.mark.parametrize(
    ("chunk_size", "chunk_overlap"),
    [
        (0, 0),
        (-10, 0),
        (100, -1),
        (100, 100),
        (100, 120),
    ],
)
def test_split_text_rejects_invalid_params(chunk_size: int, chunk_overlap: int) -> None:
    with pytest.raises(ValueError):
        split_text("Valid text", chunk_size=chunk_size, chunk_overlap=chunk_overlap)


def test_split_text_empty_and_whitespace() -> None:
    assert split_text("") == []
    assert split_text("   \n\n\t\r\n  ") == []


def test_split_text_short_text_single_chunk() -> None:
    text = "  Horários do 1.º semestre\r\nESTiG - UPB  "
    assert split_text(text, chunk_size=200, chunk_overlap=30) == [
        "Horários do 1.º semestre\nESTiG - UPB"
    ]


def test_split_text_respects_paragraphs_and_overlap() -> None:
    p1 = "A matrícula na UPB é feita online no portal académico durante o prazo definido."
    p2 = "Os estudantes internacionais podem pedir apoio através do gabinete de relações."
    p3 = "Os horários das aulas ficam disponíveis na página de cada escola antes do semestre."
    text = f"{p1}\n\n{p2}\n\n{p3}"

    chunks = split_text(text, chunk_size=120, chunk_overlap=30)

    assert len(chunks) == 3
    assert all(len(chunk) <= 120 for chunk in chunks)
    assert chunks[0] == p1
    assert p2 in chunks[1]
    assert p3 in chunks[2]
    # Tail words from chunk 0 should carry over into chunk 1 without cutting mid-word.
    assert "prazo definido." in chunks[1]


def test_split_text_splits_long_paragraph_on_sentences_without_breaking_abbreviations() -> None:
    text = (
        "Os horários do 1.º semestre estão em estig@unipb.pt para todos os cursos. "
        "As inscrições em exames decorrem na plataforma oficial da universidade! "
        "Precisa de ajuda adicional? Contacte os serviços académicos no campus."
    )

    chunks = split_text(text, chunk_size=110, chunk_overlap=20)

    assert len(chunks) >= 3
    assert all(len(chunk) <= 110 for chunk in chunks)
    assert "1.º semestre" in chunks[0]
    assert "estig@unipb.pt" in chunks[0]


def test_split_text_handles_unbroken_long_token() -> None:
    token = "a" * 250
    chunks = split_text(token, chunk_size=100, chunk_overlap=20)

    assert [len(chunk) for chunk in chunks] == [100, 100, 90]
    assert chunks[0][-20:] == chunks[1][:20]
    assert chunks[1][-20:] == chunks[2][:20]


def test_split_text_zero_overlap() -> None:
    text = "alpha beta gamma delta epsilon zeta"
    chunks = split_text(text, chunk_size=15, chunk_overlap=0)

    assert len(chunks) >= 3
    assert all(len(chunk) <= 15 for chunk in chunks)
    assert " ".join(chunks) == text


def test_chunk_document_html_sets_metadata_and_no_page_number() -> None:
    doc = CrawledDocument(
        url="https://wiki.unipb.pt/en/mfa",
        title="MFA Setup",
        source_type="html",
        language="en",
        content_hash="abc123",
        text=(
            "Install the authenticator app on your phone before signing in.\n\n"
            "Scan the QR code shown in the UPB account portal and save your recovery codes."
        ),
    )

    chunks = chunk_document(doc, chunk_size=90, chunk_overlap=15)

    assert len(chunks) == 2
    assert [chunk.chunk_index for chunk in chunks] == [0, 1]
    assert all(chunk.document_url == doc.url for chunk in chunks)
    assert all(chunk.document_title == "MFA Setup" for chunk in chunks)
    assert all(chunk.source_type == "html" for chunk in chunks)
    assert all(chunk.language == "en" for chunk in chunks)
    assert all(chunk.page_number is None for chunk in chunks)


def test_chunk_document_pdf_preserves_page_numbers_and_continuous_index() -> None:
    doc = CrawledDocument(
        url="https://estig.unipb.pt/regulamento.pdf",
        title="Regulamento Académico",
        source_type="pdf",
        language="pt",
        content_hash="def456",
        text="Full text fallback",
        pages=[
            PdfPage(
                page_number=1,
                text=(
                    "Artigo 1. O presente regulamento define as normas de avaliação dos cursos.\n\n"
                    "Artigo 2. A frequência às aulas práticas é obrigatória para aprovação."
                ),
            ),
            PdfPage(page_number=2, text="   "),
            PdfPage(
                page_number=3,
                text="Artigo 3. O recurso pode ser realizado na época definida no calendário.",
            ),
        ],
    )

    chunks = chunk_document(doc, chunk_size=95, chunk_overlap=15)

    assert len(chunks) == 3
    assert [chunk.chunk_index for chunk in chunks] == [0, 1, 2]
    assert [chunk.page_number for chunk in chunks] == [1, 1, 3]
    assert all(chunk.source_type == "pdf" for chunk in chunks)


def test_jsonl_round_trip_and_chunk_documents(tmp_path: Path) -> None:
    docs = [
        CrawledDocument(
            url="https://estig.unipb.pt/",
            title="ESTiG",
            source_type="html",
            language="pt",
            content_hash="hash1",
            text="Informações gerais da Escola Superior de Tecnologia e Gestão.",
        ),
        CrawledDocument(
            url="https://estig.unipb.pt/guia.pdf",
            title="Guia",
            source_type="pdf",
            language="pt",
            content_hash="hash2",
            text="Página um.\n\nPágina dois.",
            pages=[
                PdfPage(page_number=1, text="Página um do guia."),
                PdfPage(page_number=2, text="Página dois do guia."),
            ],
        ),
    ]

    jsonl_path = tmp_path / "documents.jsonl"
    assert save_documents_jsonl(docs, jsonl_path) == 2

    loaded = load_documents_jsonl(jsonl_path)
    assert loaded == docs

    chunks = chunk_documents(loaded, chunk_size=200, chunk_overlap=20)
    assert len(chunks) == 3
    assert [(c.document_url, c.chunk_index, c.page_number) for c in chunks] == [
        ("https://estig.unipb.pt/", 0, None),
        ("https://estig.unipb.pt/guia.pdf", 0, 1),
        ("https://estig.unipb.pt/guia.pdf", 1, 2),
    ]
