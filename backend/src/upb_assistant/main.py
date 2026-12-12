from typing import Annotated

from fastapi import Depends, FastAPI
from pydantic import BaseModel

from upb_assistant import __version__
from upb_assistant.config import Settings, get_settings


class HealthResponse(BaseModel):
    status: str
    environment: str
    version: str


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(
        title=settings.app_name,
        version=__version__,
    )

    @application.get("/health", response_model=HealthResponse, tags=["system"])
    def health(
        current_settings: Annotated[Settings, Depends(get_settings)],
    ) -> HealthResponse:
        return HealthResponse(
            status="ok",
            environment=current_settings.app_env,
            version=__version__,
        )

    return application


app = create_app()
