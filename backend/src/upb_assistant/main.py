from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Response, status
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from upb_assistant import __version__
from upb_assistant.api.chat import router as chat_router
from upb_assistant.api.rate_limit import SlidingWindowRateLimiter
from upb_assistant.api.security import SecurityMiddleware
from upb_assistant.config import Settings, get_settings
from upb_assistant.db.session import check_db_connection


class HealthResponse(BaseModel):
    status: Literal["ok", "degraded"]
    database: Literal["ok", "unavailable"]
    environment: str
    version: str


def is_database_healthy() -> bool:
    return check_db_connection()


def _close_if_present(resource: object) -> None:
    close_fn = getattr(resource, "close", None)
    if callable(close_fn):
        close_fn()


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    try:
        yield
    finally:
        _close_if_present(getattr(application.state, "embedder", None))
        _close_if_present(getattr(application.state, "llm", None))


def create_app(settings: Settings | None = None) -> FastAPI:
    resolved_settings = settings or get_settings()
    is_production = resolved_settings.app_env == "production"
    application = FastAPI(
        title=resolved_settings.app_name,
        version=__version__,
        lifespan=lifespan,
        docs_url=None if is_production else "/docs",
        redoc_url=None if is_production else "/redoc",
        openapi_url=None if is_production else "/openapi.json",
    )
    application.state.embedder = None
    application.state.llm = None
    application.state.rate_limiter = SlidingWindowRateLimiter(
        max_requests=resolved_settings.rate_limit_requests,
        window_seconds=resolved_settings.rate_limit_window_seconds,
    )

    application.add_middleware(SecurityMiddleware)

    if resolved_settings.cors_origin_list:
        application.add_middleware(
            CORSMiddleware,
            allow_origins=resolved_settings.cors_origin_list,
            allow_credentials=False,
            allow_methods=["GET", "POST", "OPTIONS"],
            allow_headers=["Content-Type", "Accept"],
            expose_headers=["Retry-After"],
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

    application.include_router(chat_router)
    return application


app = create_app()
