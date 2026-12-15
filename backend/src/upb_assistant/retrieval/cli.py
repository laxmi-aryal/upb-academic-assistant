import argparse
from collections.abc import Sequence
from contextlib import ExitStack

from sqlalchemy.orm import Session

from upb_assistant.db.session import get_engine
from upb_assistant.embeddings import EmbeddingProvider, create_embedding_provider
from upb_assistant.retrieval.search import (
    DEFAULT_MIN_SIMILARITY,
    DEFAULT_TOP_K,
    retrieve_chunks,
)

PREVIEW_MAX_CHARS = 200


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Search indexed UPB chunks using cosine similarity.",
    )
    parser.add_argument(
        "query",
        type=str,
        help="Question in Portuguese or English to search for.",
    )
    parser.add_argument(
        "--top-k",
        type=int,
        default=DEFAULT_TOP_K,
        help=f"Maximum number of chunks to return (default: {DEFAULT_TOP_K}).",
    )
    parser.add_argument(
        "--min-similarity",
        type=float,
        default=DEFAULT_MIN_SIMILARITY,
        help=f"Minimum cosine similarity score (default: {DEFAULT_MIN_SIMILARITY}).",
    )
    parser.add_argument(
        "--language",
        choices=("pt", "en"),
        default=None,
        help="Optional language filter (pt or en).",
    )
    return parser


def _preview(text: str, max_chars: int = PREVIEW_MAX_CHARS) -> str:
    single_line = " ".join(text.split())
    if len(single_line) <= max_chars:
        return single_line
    return f"{single_line[: max_chars - 3]}..."


def main(
    argv: Sequence[str] | None = None,
    *,
    session: Session | None = None,
    embedder: EmbeddingProvider | None = None,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if not args.query.strip():
        parser.error("query must not be empty.")
    if args.top_k <= 0:
        parser.error("--top-k must be a positive integer.")
    if not -1.0 <= args.min_similarity <= 1.0:
        parser.error("--min-similarity must be between -1.0 and 1.0.")

    with ExitStack() as stack:
        active_session = session or stack.enter_context(Session(get_engine()))
        if embedder is not None:
            active_embedder = embedder
        else:
            active_embedder = create_embedding_provider()
            close_fn = getattr(active_embedder, "close", None)
            if callable(close_fn):
                stack.callback(close_fn)

        results = retrieve_chunks(
            active_session,
            args.query,
            active_embedder,
            top_k=args.top_k,
            min_similarity=args.min_similarity,
            language=args.language,
        )

    if not results:
        print("No matching chunks found above the similarity threshold.")
        return 0

    for rank, item in enumerate(results, start=1):
        page_suffix = f" (p. {item.page_number})" if item.page_number is not None else ""
        print(f"{rank}. [{item.score:.3f}] {item.document_title}{page_suffix}")
        print(f"   {item.document_url}")
        print(f"   {_preview(item.content)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
