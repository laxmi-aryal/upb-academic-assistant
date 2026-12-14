import json

import pytest

from upb_assistant.ingestion import cli
from upb_assistant.ingestion.crawler import CrawledDocument


def test_resolve_seed_urls_defaults_and_browser_mode():
    ssr_only = cli.resolve_seed_urls(None, use_browser=False)
    with_browser = cli.resolve_seed_urls(None, use_browser=True)
    custom = cli.resolve_seed_urls(["https://estig.unipb.pt/"], use_browser=True)

    assert "https://estig.unipb.pt/" in ssr_only
    assert "https://unipb.pt/" not in ssr_only
    assert "https://unipb.pt/" in with_browser
    assert "https://esact.unipb.pt/" in with_browser
    assert custom == ["https://estig.unipb.pt/"]


def test_cli_rejects_non_positive_max_pages():
    with pytest.raises(SystemExit) as exc_info:
        cli.main(["--max-pages", "0"])
    assert exc_info.value.code == 2


def test_cli_main_writes_jsonl_output(monkeypatch, tmp_path, capsys):
    fake_doc = CrawledDocument(
        url="https://estig.unipb.pt/",
        title="ESTiG",
        source_type="html",
        language="pt",
        content_hash="a" * 64,
        text="Bem-vindo a ESTiG",
    )
    captured: dict[str, object] = {}

    def fake_crawl(seed_urls, fetcher, *, max_pages, spa_fetcher):
        captured["seed_urls"] = list(seed_urls)
        captured["max_pages"] = max_pages
        captured["spa_fetcher"] = spa_fetcher
        return [fake_doc]

    monkeypatch.setattr(cli, "crawl", fake_crawl)
    output_file = tmp_path / "documents.jsonl"

    exit_code = cli.main(
        [
            "--max-pages",
            "5",
            "--delay",
            "0",
            "--seed",
            "https://estig.unipb.pt/",
            "--output",
            str(output_file),
        ]
    )

    assert exit_code == 0
    assert captured["seed_urls"] == ["https://estig.unipb.pt/"]
    assert captured["max_pages"] == 5
    assert captured["spa_fetcher"] is None

    lines = output_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 1
    assert json.loads(lines[0])["title"] == "ESTiG"
    assert "Saved 1 documents" in capsys.readouterr().out
