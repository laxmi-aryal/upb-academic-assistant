from fastapi.testclient import TestClient

from upb_assistant import __version__
from upb_assistant.config import Settings, get_settings
from upb_assistant.main import create_app, is_database_healthy


def test_health_endpoint_ok() -> None:
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, app_env="test")
    app.dependency_overrides[is_database_healthy] = lambda: True

    client = TestClient(app)
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "database": "ok",
        "environment": "test",
        "version": __version__,
    }


def test_health_endpoint_when_database_unavailable() -> None:
    app = create_app()
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None, app_env="test")
    app.dependency_overrides[is_database_healthy] = lambda: False

    client = TestClient(app)
    response = client.get("/health")

    assert response.status_code == 503
    assert response.json() == {
        "status": "degraded",
        "database": "unavailable",
        "environment": "test",
        "version": __version__,
    }
