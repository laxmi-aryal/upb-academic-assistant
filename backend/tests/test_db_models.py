from pgvector.sqlalchemy import Vector

from upb_assistant.config import get_settings
from upb_assistant.db.models import Base, Chunk, Document


def test_tables_are_registered() -> None:
    assert "documents" in Base.metadata.tables
    assert "chunks" in Base.metadata.tables


def test_document_table_schema() -> None:
    table = Document.__table__
    expected_columns = {
        "id",
        "url",
        "title",
        "source_type",
        "language",
        "content_hash",
        "created_at",
        "updated_at",
    }
    assert expected_columns.issubset(table.columns.keys())
    assert table.c.url.unique is True
    assert table.c.content_hash.nullable is False


def test_chunk_table_schema() -> None:
    table = Chunk.__table__
    embedding_column = table.c.embedding

    assert isinstance(embedding_column.type, Vector)
    assert embedding_column.type.dim == get_settings().embedding_dimensions
    assert table.c.page_number.nullable is True

    foreign_keys = list(table.c.document_id.foreign_keys)
    assert len(foreign_keys) == 1
    assert foreign_keys[0].target_fullname == "documents.id"
    assert foreign_keys[0].ondelete == "CASCADE"
