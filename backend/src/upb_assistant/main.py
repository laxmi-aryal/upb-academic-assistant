from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Response, status
from pydantic import BaseModel

from upb_assistant import __version__
from upb_assistant.config import Settings, get_settings
from upb_assistant.db.session import check_db_connection


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    database: Literal["ok", "unavailable"]
    environment: str
    version: str


def is_database_healthy() -> bool:
    return check_db_connection()


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(
        title=settings.app_name,
        version=__version__,
    )

    @application.get("/health", response_model=HealthResponse, tags=["system"])
    def health(
        response: Response,
        current_settings: Annotated[Settings, Depends(get_settings)],
        db_ok: Annotated[bool, Depends(is_database_healthy)],
    ) -> HealthResponse:
        if not db_ok:
            response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return HealthResponse(
            status="ok" if db_ok else "degraded",
            database="ok" if db_ok else "unavailable",
            environment=current_settings.app_env,
            version=__version__,
        )

    return application


app = create_app()
