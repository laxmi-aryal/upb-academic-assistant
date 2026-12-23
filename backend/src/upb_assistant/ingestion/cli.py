import argparse
from collections.abc import Sequence
from contextlib import ExitStack
from pathlib import Path

from upb_assistant.ingestion.browser_fetcher import BrowserFetcher
from upb_assistant.ingestion.crawler import crawl, save_documents_jsonl
from upb_assistant.ingestion.fetcher import PoliteFetcher

DEFAULT_SSR_SEEDS = (
    "https://estig.unipb.pt/",
    "https://esa.unipb.pt/",
    "https://ese.ipb.pt/",
    "https://essa.unipb.pt/",
    "https://bibliotecas.unipb.pt/",
    "https://wiki.unipb.pt/en/ccom/public/MFA",
)

DEFAULT_SPA_SEEDS = (
    "https://unipb.pt/",
    "https://esact.unipb.pt/",
)

DEFAULT_OUTPUT_PATH = Path(__file__).resolve().parents[4] / "data" / "raw" / "documents.jsonl"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Crawl public UPB pages and linked PDFs into a JSONL file.",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=50,
        help="Maximum number of URLs to fetch (default: 50).",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=1.0,
        help="Polite delay in seconds between requests to the same domain (default: 1.0).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_PATH,
        help="Output JSONL path (default: data/raw/documents.jsonl).",
    )
    parser.add_argument(
        "--seed",
        action="append",
        dest="seeds",
        help="Seed URL to start crawling from (can be passed multiple times).",
    )
    parser.add_argument(
        "--use-browser",
        action="store_true",
        help="Enable Playwright BrowserFetcher for JS SPA domains (unipb.pt, esact.unipb.pt).",
    )
    return parser


def resolve_seed_urls(seeds: Sequence[str] | None, use_browser: bool) -> list[str]:
    if seeds:
        return list(seeds)
    if use_browser:
        return [*DEFAULT_SSR_SEEDS, *DEFAULT_SPA_SEEDS]
    return list(DEFAULT_SSR_SEEDS)


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.max_pages <= 0:
        parser.error("--max-pages must be a positive integer.")

    seed_urls = resolve_seed_urls(args.seeds, args.use_browser)

    with ExitStack() as stack:
        fetcher = stack.enter_context(PoliteFetcher(delay_seconds=args.delay))
        spa_fetcher = (
            stack.enter_context(BrowserFetcher(delay_seconds=args.delay))
            if args.use_browser
            else None
        )
        documents = crawl(
            seed_urls,
            fetcher,
            max_pages=args.max_pages,
            spa_fetcher=spa_fetcher,
        )

    saved_count = save_documents_jsonl(documents, args.output)
    print(f"Saved {saved_count} documents to {args.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
