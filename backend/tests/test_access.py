"""Права ролей: матрица core/permissions.py действительно применяется ко всем маршрутам."""

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import Settings, get_settings
from app.main import app

client = TestClient(app)
API = "/api/v1"
ID = "00000000-0000-0000-0000-000000000000"
PUBLIC = {"/api/v1/auth/otp", "/api/v1/auth/verify"}


def call(method: str, path: str, role: str, **kwargs) -> int:
    return client.request(method, API + path, headers={"X-Demo-Role": role}, **kwargs).status_code


@pytest.mark.parametrize(
    ("method", "path", "role"),
    [
        ("GET", f"/farms/{ID}", "avp"),  # деньги хозяйства каналу не видны
        ("GET", f"/farms/{ID}", "worker"),
        ("GET", "/runs/r_0000000000_user/cashflow", "avp"),
        ("GET", "/runs/r_0000000000_user/cashflow", "worker"),
        ("POST", "/runs/r_0000000000_user/stress", "avp"),
        ("GET", "/strategies/s_0000000000_user", "avp"),
        ("POST", "/farms/demo/strategies:generate", "worker"),
        ("POST", "/strategies", "worker"),
        ("POST", "/canals", "farmer"),
        ("PUT", f"/canals/{ID}/supply", "farmer"),
        ("POST", f"/canals/{ID}/coordinate", "farmer"),
        ("POST", f"/canal-proposals/{ID}:respond", "avp"),  # согласие даёт только хозяйство
        ("GET", f"/canals/{ID}/farms?season=2027", "analyst"),
        ("GET", "/farms", "agronomist"),  # нужен доступ по приглашению, его ещё нет
        ("GET", "/farms", "hacker"),
    ],
)
def test_role_without_right_gets_403(method, path, role):
    assert call(method, path, role, json={} if method != "GET" else None) == 403


def test_allowed_roles_pass():
    assert call("GET", "/strategies/s_0000000000_user", "worker") == 404
    assert call("POST", "/canals", "avp", json={}) == 422
    assert call("GET", "/data-sources", "analyst") == 200


def test_api_is_closed_without_demo_mode(monkeypatch):
    monkeypatch.setattr(get_settings(), "demo_mode", False)
    schema = client.get("/openapi.json").json()
    opened = []
    for path, operations in schema["paths"].items():
        if not path.startswith(API) or path in PUBLIC:
            continue
        url = path
        for name in ("farm_id", "field_id", "canal_id", "plan_id", "proposal_id", "run_id",
                     "strategy_id", "session_id", "job_id", "metric_ref", "district_id"):
            url = url.replace("{" + name + "}", ID)
        for method in operations:
            status = client.request(method.upper(), url).status_code
            if status not in (501, 503):
                opened.append((method, path, status))
    assert opened == []


def test_default_secret_is_rejected_outside_dev():
    with pytest.raises(ValidationError):
        Settings(environment="production", _env_file=None)
    with pytest.raises(ValidationError):
        Settings(environment="production", jwt_secret="change-me-in-production", _env_file=None)
    assert Settings(environment="production", jwt_secret="x" * 40, _env_file=None)
    assert Settings(environment="dev", _env_file=None)
