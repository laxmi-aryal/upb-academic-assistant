from pathlib import Path

from upb_assistant.ingestion.html_parser import compute_content_hash, parse_html

FIXTURES_DIR = Path(__file__).parent / "fixtures"


def test_parse_html_cleans_noise_keeps_sentences_and_extracts_nav_links():
    html = """
    <html lang="pt">
      <head>
        <title>ESTiG
          - Cursos</title>
        <style>body { color: red; }</style>
      </head>
      <body>
        <header><h1>UPB Header</h1></header>
        <nav>
          <a href="/cursos#top">Cursos</a>
          <a href="/cursos">Cursos Duplicate</a>
          <a href="mailto:estig@unipb.pt">Email</a>
        </nav>
        <div>
          <h1>Engenharia Informática</h1>
            <p>Veja o <a href="/docs/plano.pdf">plano</a> para <strong>2026</strong>.</p>
        </div>
        <script>console.log("tracking")</script>
        <footer>Copyright UPB</footer>
      </body>
    </html>
    """

    page = parse_html(html, "https://estig.unipb.pt/")

    assert page.url == "https://estig.unipb.pt/"
    assert page.title == "ESTiG - Cursos"
    assert page.text == "Engenharia Informática\nVeja o plano para 2026."
    assert "UPB Header" not in page.text
    assert "tracking" not in page.text
    assert "Copyright UPB" not in page.text
    assert page.links == [
        "https://estig.unipb.pt/cursos",
        "https://estig.unipb.pt/docs/plano.pdf",
    ]


def test_parse_html_extracts_wiki_template_contents_only():
    html = """
    <html>
      <head><title>MFA Setup | wiki</title></head>
      <body>
        <div id="root">
          <page locale="en">
            <template slot="contents">
              <h1>MFA Setup Guide</h1>
              <p>Open <a href="/en/id">ID.UPB</a> and click <strong>Next</strong>.</p>
            </template>
            <template slot="comments">
              <p>User comment that should be ignored.</p>
            </template>
          </page>
        </div>
      </body>
    </html>
    """

    page = parse_html(html, "https://wiki.unipb.pt/en/ccom/public/MFA")

    assert page.title == "MFA Setup | wiki"
    assert page.language == "en"
    assert page.text == "MFA Setup Guide\nOpen ID.UPB and click Next."
    assert "ignored" not in page.text
    assert page.links == ["https://wiki.unipb.pt/en/id"]


def test_parse_html_prefers_main_when_present():
    html = """
    <html>
      <body>
        <div class="banner">Cookie banner text</div>
        <main>
          <h1>Admissions</h1>
          <p>Applications for international students are open for the next semester.</p>
        </main>
      </body>
    </html>
    """

    page = parse_html(html, "https://unipb.pt/admissions")

    assert page.title == "Admissions"
    assert "Cookie banner" not in page.text
    assert "Applications for international students" in page.text
    assert page.language == "en"


def test_parse_html_detects_language_even_when_html_lang_is_wrong():
    pt_html = """
    <html lang="en">
      <body>
        <p>Informações para candidatos com candidatura aberta para uma licenciatura.</p>
      </body>
    </html>
    """
    pt_service_html = """
    <html lang="en">
      <body>
        <h1>Secretaria de Alunos</h1>
        <p>Apoio à Gestão da Atividade Letiva e Interface com os Serviços Académicos da UPB.</p>
      </body>
    </html>
    """
    pt_table_html = """
    <html lang="en">
      <body>
        <h1>Matemática</h1>
        <p>Álgebra Linear e Geometria Analítica - Engenharia Informática</p>
      </body>
    </html>
    """
    en_with_upb_name = """
    <html lang="pt">
      <body>
        <p>Applications for international students at Universidade Politécnica de Bragança
        are open for the next semester.</p>
      </body>
    </html>
    """
    short_en_html = '<html lang="en-US"><body><p>Welcome</p></body></html>'

    assert parse_html(pt_html, "https://estig.unipb.pt/candidaturas").language == "pt"
    assert parse_html(pt_service_html, "https://estig.unipb.pt/secretaria").language == "pt"
    assert parse_html(pt_table_html, "https://estig.unipb.pt/matematica").language == "pt"
    assert parse_html(en_with_upb_name, "https://estig.unipb.pt/admissions").language == "en"
    assert parse_html(short_en_html, "https://estig.unipb.pt/welcome").language == "en"


def test_compute_content_hash_depends_only_on_clean_text():
    html_a = "<html><body><script>var a=1;</script><p>Academic   Calendar</p></body></html>"
    html_b = (
        "<html><body><nav>Menu</nav><p>Academic Calendar</p><footer>2026</footer></body></html>"
    )
    html_c = "<html><body><p>Academic Calendar 2027</p></body></html>"

    page_a = parse_html(html_a, "https://unipb.pt/calendar")
    page_b = parse_html(html_b, "https://unipb.pt/calendar")
    page_c = parse_html(html_c, "https://unipb.pt/calendar")

    assert len(page_a.content_hash) == 64
    assert page_a.content_hash == compute_content_hash("Academic Calendar")
    assert page_a.content_hash == page_b.content_hash
    assert page_a.content_hash != page_c.content_hash


def test_parse_html_real_wiki_fixture():
    raw_html = (FIXTURES_DIR / "wiki_mfa.html").read_bytes()

    page = parse_html(raw_html, "https://wiki.unipb.pt/en/ccom/public/MFA")

    assert page.title == "How to setup MFA | wiki"
    assert page.language == "en"
    assert len(page.text) > 5000
    assert "Multi-Factor Authentication (MFA) Setup Guide" in page.text
    assert "Recovery Authentication Codes" in page.text
    assert len(page.content_hash) == 64
    assert "https://wiki.unipb.pt/en/ccom/public/MFA-Microsoft" in page.links
    assert "https://wiki.unipb.pt/pt/ccom/public/Certificates/Personal" in page.links
    assert all(link.startswith(("http://", "https://")) for link in page.links)


def test_parse_html_real_ese_fixture():
    raw_html = (FIXTURES_DIR / "ese_home.html").read_bytes()

    page = parse_html(raw_html, "https://ese.ipb.pt/")

    assert page.title == "Escola Superior de Educação - Home"
    assert page.language == "pt"
    assert len(page.text) > 500
    assert "Estudar na ESE" in page.text
    assert len(page.content_hash) == 64
    assert len(page.links) > 10
    assert all(link.startswith(("http://", "https://")) for link in page.links)
