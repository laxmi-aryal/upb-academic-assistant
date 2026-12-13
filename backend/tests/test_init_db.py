from sqlalchemy import create_engine, inspect

from upb_assistant.db.init_db import init_db


def test_init_db_creates_tables() -> None:
    engine = create_engine("sqlite:///:memory:")
    try:
        init_db(engine)
        table_names = set(inspect(engine).get_table_names())
        assert {"documents", "chunks"}.issubset(table_names)
    finally:
        engine.dispose()
