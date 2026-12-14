import io

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from upb_assistant.ingestion.html_parser import compute_content_hash
from upb_assistant.ingestion.pdf_parser import PdfPage, parse_pdf


def _make_pdf(
    page_texts: list[str],
    title: str | None = None,
    user_password: str | None = None,
) -> bytes:
    writer = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font)

    for text in page_texts:
        page = writer.add_blank_page(width=612, height=792)
        if text:
            page[NameObject("/Resources")] = DictionaryObject(
                {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
            )
            stream = DecodedStreamObject()
            escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            stream.set_data(f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1"))
            page[NameObject("/Contents")] = writer._add_object(stream)

    if title is not None:
        writer.add_metadata({"/Title": title})
    if user_password is not None:
        writer.encrypt(user_password=user_password)

    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def test_parse_pdf_extracts_pages_with_page_numbers_and_metadata():
    pdf_bytes = _make_pdf(
        [
            "The exam rules for students.",
            "",
            "You can view the schedule online.",
        ],
        title="Academic Calendar 2026",
    )

    parsed = parse_pdf(pdf_bytes, "https://estig.unipb.pt/docs/calendar.pdf")

    assert parsed is not None
    assert parsed.url == "https://estig.unipb.pt/docs/calendar.pdf"
    assert parsed.title == "Academic Calendar 2026"
    assert parsed.language == "en"
    assert parsed.pages == [
        PdfPage(page_number=1, text="The exam rules for students."),
        PdfPage(page_number=3, text="You can view the schedule online."),
    ]
    assert parsed.text == "The exam rules for students.\n\nYou can view the schedule online."
    assert len(parsed.content_hash) == 64
    assert parsed.content_hash == compute_content_hash(parsed.text)


def test_parse_pdf_falls_back_to_url_filename_and_detects_portuguese():
    pdf_bytes = _make_pdf(
        ["Regras para estudantes com inscricao nas unidades curriculares dos cursos."]
    )

    parsed = parse_pdf(
        pdf_bytes,
        "https://estig.unipb.pt/docs/Regulamento%20de_Avaliacao-2026.pdf#page=2",
    )

    assert parsed is not None
    assert parsed.url == "https://estig.unipb.pt/docs/Regulamento%20de_Avaliacao-2026.pdf"
    assert parsed.title == "Regulamento de Avaliacao 2026"
    assert parsed.language == "pt"


def test_parse_pdf_returns_none_for_invalid_empty_or_locked_pdfs():
    locked_pdf = _make_pdf(["Secret document"], user_password="secret")

    assert parse_pdf(b"", "https://estig.unipb.pt/docs/empty.pdf") is None
    assert parse_pdf(b"<html>Not a PDF</html>", "https://estig.unipb.pt/docs/bad.pdf") is None
    assert parse_pdf(locked_pdf, "https://estig.unipb.pt/docs/locked.pdf") is None


def test_parse_pdf_handles_blank_scanned_pdf_cleanly():
    blank_pdf = _make_pdf(["", ""])

    parsed = parse_pdf(blank_pdf, "https://estig.unipb.pt/docs/scanned_form.pdf")

    assert parsed is not None
    assert parsed.pages == []
    assert parsed.text == ""
    assert parsed.title == "scanned form"
