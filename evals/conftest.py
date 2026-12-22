"""Shared test setup.

Existing API tests exercise endpoint behavior, not auth, so they run with
AUTH_DISABLED=true. evals/test_auth_hitl_mcp.py turns auth back on per test.
"""
import pytest


@pytest.fixture(autouse=True)
def _auth_disabled_by_default(monkeypatch):
    monkeypatch.setenv("AUTH_DISABLED", "true")
    yield
