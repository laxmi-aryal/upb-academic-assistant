from sqlalchemy import create_engine

from upb_assistant.db.session import check_db_connection


def test_check_db_connection_returns_true_for_working_engine() -> None:
    engine = create_engine("sqlite:///:memory:")
    try:
        assert check_db_connection(engine) is True
    finally:
        engine.dispose()


def test_check_db_connection_returns_false_for_broken_engine() -> None:
    engine = create_engine("sqlite:///nonexistent_dir/missing.db")
    try:
        assert check_db_connection(engine) is False
    finally:
        engine.dispose()
