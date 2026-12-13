from sqlalchemy import Engine, text

from upb_assistant.db.models import Base
from upb_assistant.db.session import get_engine


def init_db(engine: Engine | None = None) -> None:
    target_engine = engine or get_engine()
    if target_engine.dialect.name == "postgresql":
        with target_engine.begin() as connection:
            connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(bind=target_engine)


if __name__ == "__main__":
    init_db()
    print("Database initialized.")
