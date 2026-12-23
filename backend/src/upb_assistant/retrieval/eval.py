import argparse
import json
from collections.abc import Sequence
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy.orm import Session

from upb_assistant.db.session import get_engine
from upb_assistant.embeddings import EmbeddingProvider, create_embedding_provider
from upb_assistant.ingestion.urls import normalize_url
from upb_assistant.retrieval.search import (
    DEFAULT_MIN_SIMILARITY,
    DEFAULT_TOP_K,
    retrieve_chunks,
)

DEFAULT_QUESTIONS_PATH = Path(__file__).resolve().parents[3] / "evals" / "questions.json"


@dataclass(frozen=True)
class EvalQuestion:
    id: str
    language: str
    question: str
    expected_urls: list[str]
    in_scope: bool


@dataclass(frozen=True)
class QuestionResult:
    question: EvalQuestion
    passed: bool
    reciprocal_rank: float
    top_score: float | None
    retrieved_urls: list[str]


@dataclass(frozen=True)
class EvalReport:
    top_k: int
    min_similarity: float
    total_in_scope: int
    in_scope_hits: int
    recall_at_k: float
    mrr: float
    total_out_of_scope: int
    out_of_scope_rejected: int
    out_of_scope_rejection_rate: float
    results: list[QuestionResult]


def _canonical(url: str) -> str:
    return normalize_url(url) or url.strip()


def load_eval_questions(path: Path) -> list[EvalQuestion]:
    """Load and validate evaluation questions from a JSON file."""
    raw_items = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw_items, list):
        raise ValueError("Evaluation dataset must be a JSON list.")

    questions: list[EvalQuestion] = []
    seen_ids: set[str] = set()
    for item in raw_items:
        qid = str(item["id"]).strip()
        if not qid or qid in seen_ids:
            raise ValueError(f"Invalid or duplicate question id: {qid!r}")
        seen_ids.add(qid)

        language = str(item["language"]).strip().lower()
        if language not in {"pt", "en"}:
            raise ValueError(f"Unsupported language {language!r} for question {qid!r}")

        text = str(item["question"]).strip()
        if not text:
            raise ValueError(f"Question text cannot be empty for {qid!r}")

        in_scope = bool(item["in_scope"])
        expected_urls = [str(url).strip() for url in item.get("expected_urls", [])]
        if in_scope and not expected_urls:
            raise ValueError(f"In-scope question {qid!r} must have at least one expected URL.")
        if not in_scope and expected_urls:
            raise ValueError(f"Out-of-scope question {qid!r} must not list expected URLs.")

        questions.append(
            EvalQuestion(
                id=qid,
                language=language,
                question=text,
                expected_urls=expected_urls,
                in_scope=in_scope,
            )
        )

    return questions


def evaluate_retrieval(
    session: Session,
    questions: Sequence[EvalQuestion],
    embedder: EmbeddingProvider,
    *,
    top_k: int = DEFAULT_TOP_K,
    min_similarity: float = DEFAULT_MIN_SIMILARITY,
) -> EvalReport:
    """Run retrieval for every evaluation question and compute Recall@K, MRR, and OOS rejection."""
    results: list[QuestionResult] = []
    in_scope_hits = 0
    total_in_scope = 0
    rr_sum = 0.0
    out_of_scope_rejected = 0
    total_out_of_scope = 0

    for item in questions:
        chunks = retrieve_chunks(
            session,
            item.question,
            embedder,
            top_k=top_k,
            min_similarity=min_similarity,
        )
        top_score = chunks[0].score if chunks else None

        ranked_urls: list[str] = []
        for chunk in chunks:
            canonical = _canonical(chunk.document_url)
            if canonical not in ranked_urls:
                ranked_urls.append(canonical)

        if item.in_scope:
            total_in_scope += 1
            expected = {_canonical(url) for url in item.expected_urls}
            rank = next(
                (idx for idx, url in enumerate(ranked_urls, start=1) if url in expected),
                None,
            )
            passed = rank is not None
            rr = 1.0 / rank if rank is not None else 0.0
            if passed:
                in_scope_hits += 1
            rr_sum += rr
        else:
            total_out_of_scope += 1
            passed = len(chunks) == 0
            rr = 0.0
            if passed:
                out_of_scope_rejected += 1

        results.append(
            QuestionResult(
                question=item,
                passed=passed,
                reciprocal_rank=rr,
                top_score=top_score,
                retrieved_urls=ranked_urls,
            )
        )

    recall_at_k = in_scope_hits / total_in_scope if total_in_scope else 0.0
    mrr = rr_sum / total_in_scope if total_in_scope else 0.0
    oos_rate = out_of_scope_rejected / total_out_of_scope if total_out_of_scope else 0.0

    return EvalReport(
        top_k=top_k,
        min_similarity=min_similarity,
        total_in_scope=total_in_scope,
        in_scope_hits=in_scope_hits,
        recall_at_k=recall_at_k,
        mrr=mrr,
        total_out_of_scope=total_out_of_scope,
        out_of_scope_rejected=out_of_scope_rejected,
        out_of_scope_rejection_rate=oos_rate,
        results=results,
    )


def format_report(report: EvalReport, *, show_misses: bool = False) -> str:
    """Format evaluation metrics as a readable terminal summary."""
    lines = [
        f"Retrieval Evaluation (top_k={report.top_k}, min_similarity={report.min_similarity:.2f})",
        (
            f"  Recall@{report.top_k}: {report.recall_at_k * 100:.1f}% "
            f"({report.in_scope_hits}/{report.total_in_scope})"
        ),
        f"  MRR: {report.mrr:.3f}",
        (
            f"  Out-of-scope rejection: {report.out_of_scope_rejection_rate * 100:.1f}% "
            f"({report.out_of_scope_rejected}/{report.total_out_of_scope})"
        ),
    ]

    for lang in ("pt", "en"):
        subset = [r for r in report.results if r.question.in_scope and r.question.language == lang]
        if subset:
            hits = sum(1 for r in subset if r.passed)
            lines.append(f"  {lang.upper()} Recall@{report.top_k}: {hits}/{len(subset)}")

    if show_misses:
        misses = [r for r in report.results if not r.passed]
        if misses:
            lines.append("")
            lines.append(f"Misses ({len(misses)}):")
            for miss in misses:
                score = f"{miss.top_score:.3f}" if miss.top_score is not None else "none"
                tag = "IN-SCOPE" if miss.question.in_scope else "OOS-LEAK"
                lines.append(
                    f"  - [{tag}] {miss.question.id} (top_score={score}): {miss.question.question}"
                )
                if miss.retrieved_urls:
                    lines.append(f"    got: {miss.retrieved_urls[0]}")

    return "\n".join(lines)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Evaluate UPB retrieval Recall@K, MRR, and out-of-scope rejection.",
    )
    parser.add_argument(
        "--questions",
        type=Path,
        default=DEFAULT_QUESTIONS_PATH,
        help="Path to evaluation questions JSON (default: backend/evals/questions.json).",
    )
    parser.add_argument(
        "--top-k",
        type=int,
        default=DEFAULT_TOP_K,
        help=f"Maximum chunks to retrieve per question (default: {DEFAULT_TOP_K}).",
    )
    parser.add_argument(
        "--min-similarity",
        type=float,
        default=DEFAULT_MIN_SIMILARITY,
        help=f"Minimum cosine similarity threshold (default: {DEFAULT_MIN_SIMILARITY}).",
    )
    parser.add_argument(
        "--show-misses",
        action="store_true",
        help="Print missed in-scope questions and leaked out-of-scope questions.",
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

    if args.top_k <= 0:
        parser.error("--top-k must be a positive integer.")
    if not -1.0 <= args.min_similarity <= 1.0:
        parser.error("--min-similarity must be between -1.0 and 1.0.")
    if not args.questions.exists():
        parser.error(f"Questions file not found: {args.questions}")

    questions = load_eval_questions(args.questions)

    with ExitStack() as stack:
        active_session = session or stack.enter_context(Session(get_engine()))
        if embedder is not None:
            active_embedder = embedder
        else:
            active_embedder = create_embedding_provider()
            close_fn = getattr(active_embedder, "close", None)
            if callable(close_fn):
                stack.callback(close_fn)

        report = evaluate_retrieval(
            active_session,
            questions,
            active_embedder,
            top_k=args.top_k,
            min_similarity=args.min_similarity,
        )

    print(format_report(report, show_misses=args.show_misses))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
