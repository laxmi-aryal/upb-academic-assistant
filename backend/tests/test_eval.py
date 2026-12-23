import json
from collections.abc import Iterator, Sequence
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from upb_assistant.config import get_settings
from upb_assistant.db.init_db import init_db
from upb_assistant.ingestion.crawler import CrawledDocument
from upb_assistant.ingestion.indexer import index_documents
from upb_assistant.retrieval import eval as retrieval_eval
from upb_assistant.retrieval.eval import (
    DEFAULT_QUESTIONS_PATH,
    EvalQuestion,
    evaluate_retrieval,
    load_eval_questions,
)


class FakeEvalEmbedder:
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
        if any(word in lowered for word in ("secretaria", "secretariat", "horário")):
            vec[0] = 1.0
        elif any(word in lowered for word in ("mfa", "authenticator", "multifator")):
            vec[1] = 1.0
        elif any(word in lowered for word in ("biblioteca", "library")):
            vec[2] = 1.0
        else:
            vec[3] = 1.0
        return vec


@pytest.fixture
def seeded_session() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")
    init_db(engine)
    try:
        with Session(engine) as session:
            docs = [
                CrawledDocument(
                    url="https://estig.unipb.pt/a-estig/servicossetores/secretaria-de-alunos",
                    title="Secretaria de Alunos",
                    source_type="html",
                    language="pt",
                    content_hash="h-sec",
                    text="Horário da Secretaria de Alunos da ESTiG.",
                ),
                CrawledDocument(
                    url="https://wiki.unipb.pt/en/ccom/public/MFA",
                    title="How to setup MFA",
                    source_type="html",
                    language="en",
                    content_hash="h-mfa",
                    text="Install an authenticator app to set up MFA.",
                ),
            ]
            index_documents(session, docs, FakeEvalEmbedder())
            yield session
    finally:
        engine.dispose()


def test_questions_json_dataset_is_valid() -> None:
    questions = load_eval_questions(DEFAULT_QUESTIONS_PATH)

    in_scope = [q for q in questions if q.in_scope]
    out_of_scope = [q for q in questions if not q.in_scope]

    assert len(in_scope) >= 25
    assert len(out_of_scope) >= 5
    assert any(q.language == "pt" for q in in_scope)
    assert any(q.language == "en" for q in in_scope)
    assert all(url.startswith(("http://", "https://")) for q in in_scope for url in q.expected_urls)


def test_evaluate_retrieval_computes_recall_mrr_and_oos_rejection(
    seeded_session: Session,
) -> None:
    questions = [
        EvalQuestion(
            id="q1",
            language="pt",
            question="Qual é o horário da Secretaria de Alunos?",
            expected_urls=["https://estig.unipb.pt/a-estig/servicossetores/secretaria-de-alunos/"],
            in_scope=True,
        ),
        EvalQuestion(
            id="q2",
            language="en",
            question="How do I set up MFA?",
            expected_urls=["https://wiki.unipb.pt/en/ccom/public/MFA"],
            in_scope=True,
        ),
        EvalQuestion(
            id="q3",
            language="pt",
            question="Qual é o horário da biblioteca?",
            expected_urls=["https://bibliotecas.unipb.pt/"],
            in_scope=True,
        ),
        EvalQuestion(
            id="oos1",
            language="en",
            question="Who won the World Cup?",
            expected_urls=[],
            in_scope=False,
        ),
    ]

    report = evaluate_retrieval(
        seeded_session,
        questions,
        FakeEvalEmbedder(),
        top_k=5,
        min_similarity=0.5,
    )

    assert report.total_in_scope == 3
    assert report.in_scope_hits == 2
    assert report.recall_at_k == pytest.approx(2 / 3)
    assert report.mrr == pytest.approx(2 / 3)
    assert report.total_out_of_scope == 1
    assert report.out_of_scope_rejected == 1
    assert report.out_of_scope_rejection_rate == pytest.approx(1.0)


def test_load_eval_questions_rejects_invalid_entries(tmp_path: Path) -> None:
    bad_file = tmp_path / "bad.json"
    bad_file.write_text(
        json.dumps(
            [
                {
                    "id": "q1",
                    "language": "pt",
                    "question": "Pergunta sem URL",
                    "expected_urls": [],
                    "in_scope": True,
                }
            ]
        ),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="expected URL"):
        load_eval_questions(bad_file)


def test_eval_cli_prints_summary_and_misses(
    seeded_session: Session,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    questions_file = tmp_path / "questions.json"
    questions_file.write_text(
        json.dumps(
            [
                {
                    "id": "q1",
                    "language": "en",
                    "question": "How do I set up MFA?",
                    "expected_urls": ["https://wiki.unipb.pt/en/ccom/public/MFA"],
                    "in_scope": True,
                },
                {
                    "id": "q2",
                    "language": "pt",
                    "question": "Qual é o horário da biblioteca?",
                    "expected_urls": ["https://bibliotecas.unipb.pt/"],
                    "in_scope": True,
                },
            ]
        ),
        encoding="utf-8",
    )

    exit_code = retrieval_eval.main(
        ["--questions", str(questions_file), "--top-k", "5", "--show-misses"],
        session=seeded_session,
        embedder=FakeEvalEmbedder(),
    )

    assert exit_code == 0
    out = capsys.readouterr().out
    assert "Recall@5: 50.0% (1/2)" in out
    assert "Misses (1):" in out
    assert "[IN-SCOPE] q2" in out


def test_eval_cli_rejects_bad_args(tmp_path: Path) -> None:
    missing = tmp_path / "missing.json"
    with pytest.raises(SystemExit) as exc_missing:
        retrieval_eval.main(["--questions", str(missing)])
    assert exc_missing.value.code == 2

    with pytest.raises(SystemExit) as exc_top_k:
        retrieval_eval.main(["--top-k", "0"])
    assert exc_top_k.value.code == 2
