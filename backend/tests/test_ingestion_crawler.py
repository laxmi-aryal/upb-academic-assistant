import io
import json

from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from upb_assistant.ingestion.crawler import crawl, save_documents_jsonl
from upb_assistant.ingestion.fetcher import FetchResult


class _FakeFetcher:
    def __init__(self, responses: dict[str, FetchResult]) -> None:
        self._responses = responses
        self.requested: list[str] = []

    def fetch(self, url: str) -> FetchResult:
        self.requested.append(url)
        return self._responses.get(url, FetchResult(url=url, status_code=404, error="HTTP 404"))


def _make_simple_pdf(text: str, title: str) -> bytes:
    writer = PdfWriter()
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    font_ref = writer._add_object(font)
    page = writer.add_blank_page(width=612, height=792)
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font_ref})}
    )
    stream = DecodedStreamObject()
    stream.set_data(f"BT /F1 12 Tf 72 720 Td ({text}) Tj ET".encode("latin-1"))
    page[NameObject("/Contents")] = writer._add_object(stream)
    writer.add_metadata({"/Title": title})

    buffer = io.BytesIO()
    writer.write(buffer)
    return buffer.getvalue()


def test_crawl_follows_html_and_pdf_links_and_skips_excluded_paths():
    pdf_bytes = _make_simple_pdf("The exam schedule for students.", title="Exams 2026")
    home_html = b"""
    <html>
      <head><title>ESTiG Home</title></head>
      <body>
        <p>Informacoes para estudantes da escola.</p>
        <a href="/cursos">Cursos</a>
        <a href="/docs/exams.pdf">Exams PDF</a>
        <a href="https://bibliotecas.unipb.pt/cgi-bin/koha/opac-detail.pl?id=1">Book</a>
        <a href="https://external.example.com/news">External</a>
      </body>
    </html>
    """
    courses_html = b"""
    <html>
      <head><title>Cursos</title></head>
      <body>
        <p>Licenciatura em Engenharia Informatica.</p>
        <a href="/">Back home</a>
      </body>
    </html>
    """

    fetcher = _FakeFetcher(
        {
            "https://estig.unipb.pt/": FetchResult(
                url="https://estig.unipb.pt/",
                status_code=200,
                content_type="text/html; charset=utf-8",
                content=home_html,
            ),
            "https://estig.unipb.pt/cursos": FetchResult(
                url="https://estig.unipb.pt/cursos",
                status_code=200,
                content_type="text/html",
                content=courses_html,
            ),
            "https://estig.unipb.pt/docs/exams.pdf": FetchResult(
                url="https://estig.unipb.pt/docs/exams.pdf",
                status_code=200,
                content_type="application/pdf",
                content=pdf_bytes,
            ),
        }
    )

    docs = crawl(["https://estig.unipb.pt/"], fetcher, max_pages=10)

    assert len(docs) == 3
    assert [doc.source_type for doc in docs] == ["html", "html", "pdf"]
    assert docs[2].title == "Exams 2026"
    assert docs[2].pages is not None
    assert docs[2].pages[0].page_number == 1
    assert "https://bibliotecas.unipb.pt/cgi-bin/koha/opac-detail.pl?id=1" not in fetcher.requested
    assert "https://external.example.com/news" not in fetcher.requested


def test_crawl_respects_max_pages_and_routes_spa_domains():
    ssr_fetcher = _FakeFetcher(
        {
            "https://estig.unipb.pt/": FetchResult(
                url="https://estig.unipb.pt/",
                status_code=200,
                content_type="text/html",
                content=b"<html><body><p>ESTiG</p><a href='/p2'>P2</a></body></html>",
            ),
            "https://estig.unipb.pt/p2": FetchResult(
                url="https://estig.unipb.pt/p2",
                status_code=200,
                content_type="text/html",
                content=b"<html><body><p>Page 2</p></body></html>",
            ),
        }
    )
    spa_fetcher = _FakeFetcher(
        {
            "https://unipb.pt/": FetchResult(
                url="https://unipb.pt/",
                status_code=200,
                content_type="text/html",
                content=b"<html><body><p>Rendered React UPB</p></body></html>",
            ),
        }
    )

    docs = crawl(
        ["https://unipb.pt/", "https://estig.unipb.pt/"],
        ssr_fetcher,
        spa_fetcher=spa_fetcher,
        max_pages=2,
    )

    assert len(docs) == 2
    assert spa_fetcher.requested == ["https://unipb.pt/"]
    assert ssr_fetcher.requested == ["https://estig.unipb.pt/"]


def test_save_documents_jsonl_writes_utf8_records(tmp_path):
    fetcher = _FakeFetcher(
        {
            "https://estig.unipb.pt/": FetchResult(
                url="https://estig.unipb.pt/",
                status_code=200,
                content_type="text/html",
                content="<html><head><title>Educação</title></head><body><p>Bragança</p></body></html>".encode(),
            )
        }
    )
    docs = crawl(["https://estig.unipb.pt/"], fetcher, max_pages=5)
    output_file = tmp_path / "raw" / "documents.jsonl"

    written = save_documents_jsonl(docs, output_file)

    assert written == 1
    lines = output_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert "Bragança" in lines[0]
    record = json.loads(lines[0])
    assert record["title"] == "Educação"
    assert record["source_type"] == "html"


def test_crawl_deduplicates_urls_that_redirect_to_same_page():
    html = b"<html><head><title>Home</title></head><body><p>ESTiG home page</p></body></html>"
    fetcher = _FakeFetcher(
        {
            "https://estig.unipb.pt/old": FetchResult(
                url="https://estig.unipb.pt/home",
                status_code=200,
                content_type="text/html",
                content=html,
            ),
            "https://estig.unipb.pt/home": FetchResult(
                url="https://estig.unipb.pt/home",
                status_code=200,
                content_type="text/html",
                content=html,
            ),
        }
    )

    docs = crawl(
        ["https://estig.unipb.pt/old", "https://estig.unipb.pt/home"],
        fetcher,
        max_pages=5,
    )

    assert len(docs) == 1
    assert docs[0].url == "https://estig.unipb.pt/home"


def test_crawl_skips_spa_html_when_spa_fetcher_disabled_but_keeps_spa_pdfs():
    pdf_bytes = _make_simple_pdf("Regulamento geral para estudantes da UPB.", title="Edital UPB")
    estig_html = b"""
    <html>
      <head><title>ESTiG</title></head>
      <body>
        <p>Portal da Escola Superior de Tecnologia e Gestao.</p>
        <a href="https://unipb.pt/pt/upb/sobre-a-upb/reitor">Reitor SPA</a>
        <a href="https://www.esact.unipb.pt/cursos">EsACT SPA</a>
        <a href="https://unipb.pt/docs/edital.pdf">Edital PDF</a>
        <a href="/old-portal">Redirect to SPA</a>
      </body>
    </html>
    """
    fetcher = _FakeFetcher(
        {
            "https://estig.unipb.pt/": FetchResult(
                url="https://estig.unipb.pt/",
                status_code=200,
                content_type="text/html",
                content=estig_html,
            ),
            "https://unipb.pt/docs/edital.pdf": FetchResult(
                url="https://unipb.pt/docs/edital.pdf",
                status_code=200,
                content_type="application/pdf",
                content=pdf_bytes,
            ),
            "https://estig.unipb.pt/old-portal": FetchResult(
                url="https://unipb.pt/pt/home",
                status_code=200,
                content_type="text/html",
                content=b"<html><body>Skip to main content</body></html>",
            ),
        }
    )

    docs = crawl(["https://unipb.pt/", "https://estig.unipb.pt/"], fetcher, max_pages=10)

    assert [(doc.url, doc.source_type) for doc in docs] == [
        ("https://estig.unipb.pt/", "html"),
        ("https://unipb.pt/docs/edital.pdf", "pdf"),
    ]
    assert "https://unipb.pt/" not in fetcher.requested
    assert "https://unipb.pt/pt/upb/sobre-a-upb/reitor" not in fetcher.requested
    assert "https://www.esact.unipb.pt/cursos" not in fetcher.requested


def test_crawl_rotates_fairly_across_domains_in_round_robin_order():
    fetcher = _FakeFetcher(
        {
            "https://estig.unipb.pt/": FetchResult(
                url="https://estig.unipb.pt/",
                status_code=200,
                content_type="text/html",
                content=(
                    b"<html><body><p>ESTiG Home</p>"
                    b"<a href='/e1'>E1</a><a href='/e2'>E2</a><a href='/e3'>E3</a>"
                    b"</body></html>"
                ),
            ),
            "https://esa.unipb.pt/": FetchResult(
                url="https://esa.unipb.pt/",
                status_code=200,
                content_type="text/html",
                content=(
                    b"<html><body><p>ESA Home</p>"
                    b"<a href='/a1'>A1</a><a href='/a2'>A2</a>"
                    b"</body></html>"
                ),
            ),
            "https://estig.unipb.pt/e1": FetchResult(
                url="https://estig.unipb.pt/e1",
                status_code=200,
                content_type="text/html",
                content=b"<html><body><p>ESTiG 1</p></body></html>",
            ),
            "https://esa.unipb.pt/a1": FetchResult(
                url="https://esa.unipb.pt/a1",
                status_code=200,
                content_type="text/html",
                content=b"<html><body><p>ESA 1</p></body></html>",
            ),
        }
    )

    docs = crawl(
        ["https://estig.unipb.pt/", "https://esa.unipb.pt/"],
        fetcher,
        max_pages=4,
    )

    assert [doc.url for doc in docs] == [
        "https://estig.unipb.pt/",
        "https://esa.unipb.pt/",
        "https://estig.unipb.pt/e1",
        "https://esa.unipb.pt/a1",
    ]
