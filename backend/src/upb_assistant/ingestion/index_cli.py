import argparse
from collections.abc import Sequence
from contextlib import ExitStack
from pathlib import Path

from sqlalchemy.orm import Session

from upb_assistant.db.init_db import init_db
from upb_assistant.db.session import get_engine
from upb_assistant.embeddings import EmbeddingProvider, create_embedding_provider
from upb_assistant.ingestion.chunker import DEFAULT_CHUNK_OVERLAP, DEFAULT_CHUNK_SIZE
from upb_assistant.ingestion.crawler import load_documents_jsonl
from upb_assistant.ingestion.indexer import index_documents

DEFAULT_INPUT_PATH = Path(__file__).resolve().parents[4] / "data" / "raw" / "documents.jsonl"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Chunk, embed, and index crawled UPB documents into PostgreSQL.",
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=DEFAULT_INPUT_PATH,
        help="Input JSONL path (default: data/raw/documents.jsonl).",
    )
    parser.add_argument(
        "--chunk-size",
        type=int,
        default=DEFAULT_CHUNK_SIZE,
        help=f"Maximum characters per chunk (default: {DEFAULT_CHUNK_SIZE}).",
    )
    parser.add_argument(
        "--chunk-overlap",
        type=int,
        default=DEFAULT_CHUNK_OVERLAP,
        help=f"Overlapping characters between chunks (default: {DEFAULT_CHUNK_OVERLAP}).",
    )
    parser.add_argument(
        "--init-db",
        action="store_true",
        help="Initialize pgvector extension and database tables before indexing.",
    )
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    session: Session | None = None,
    embedder: EmbeddingProvider | None = None,
) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.chunk_size <= 0:
        parser.error("--chunk-size must be a positive integer.")
    if args.chunk_overlap < 0:
        parser.error("--chunk-overlap must be non-negative.")
    if args.chunk_overlap >= args.chunk_size:
        parser.error("--chunk-overlap must be smaller than --chunk-size.")
    if not args.input.exists():
        parser.error(f"Input file not found: {args.input}")

    documents = load_documents_jsonl(args.input)

    with ExitStack() as stack:
        if args.init_db and session is None:
            init_db()

        active_session = session or stack.enter_context(Session(get_engine()))
        if embedder is not None:
            active_embedder = embedder
        else:
            active_embedder = create_embedding_provider()
            close_fn = getattr(active_embedder, "close", None)
            if callable(close_fn):
                stack.callback(close_fn)

        stats = index_documents(
            active_session,
            documents,
            active_embedder,
            chunk_size=args.chunk_size,
            chunk_overlap=args.chunk_overlap,
        )

    print(
        f"Indexed {len(documents)} documents: "
        f"{stats.inserted} inserted, {stats.updated} updated, {stats.skipped} skipped "
        f"({stats.chunks_indexed} chunks indexed)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
