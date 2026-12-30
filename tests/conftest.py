"""Pytest fixtures: isolated temporary SQLite DB + storage per test, no real network calls."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


@pytest.fixture
def env(tmp_path, monkeypatch):
    db_file = tmp_path / "test.db"
    storage = tmp_path / "storage"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("STORAGE_DIR", str(storage))
    monkeypatch.setenv("SECRET_KEY", "test-secret-key-for-platform-tests-only")
    monkeypatch.setenv("AI_PROVIDER", "none")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "test-client-id")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "test-client-secret")
    monkeypatch.setenv("UNSUBSCRIBE_BASE_URL", "http://testserver")
    monkeypatch.setenv("RATE_LIMIT_AUTH_PER_MINUTE", "1000")
    monkeypatch.setenv("RATE_LIMIT_API_PER_MINUTE", "10000")
    from backend.app.config import get_settings

    get_settings.cache_clear()
    yield {"db_file": db_file, "storage": storage}
    get_settings.cache_clear()


@pytest.fixture
def client(env):
    import backend.app.campaign_worker as worker
    import backend.app.database as database
    from backend.app.database import init_db
    from backend.app.deps import get_db
    from backend.app.main import app

    engine = create_engine(f"sqlite:///{env['db_file']}", connect_args={"check_same_thread": False}, future=True)
    TestSession = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    database.engine = engine
    database.SessionLocal = TestSession
    worker.SessionLocal = TestSession
    init_db(f"sqlite:///{env['db_file']}")

    def override_get_db():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    engine.dispose()


def register(client, email: str, name: str = "Test User", password: str = "StrongPass123!"):
    resp = client.post("/api/auth/register", json={"email": email, "full_name": name, "password": password})
    assert resp.status_code == 201, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}, resp.json()["user"]


def make_pdf(text: str = "Jane Doe\nSenior Python Engineer\nSkills: Python, FastAPI, PostgreSQL, Docker\nProjects: Inventory API\nEducation: B.Sc Computer Science") -> bytes:
    """Create a minimal valid PDF with a text stream containing `text`."""
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 12 Tf 72 720 Td ({escaped}) Tj ET".encode("latin-1", errors="replace")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{i} 0 obj\n".encode() + obj + b"\nendobj\n")
    xref = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n".encode())
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode())
    out.extend(f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode())
    return bytes(out)


def sample_csv() -> bytes:
    return (
        "company,recipient_name,email,job_role,company_description,additional_context\n"
        "Acme Corp,Alex Rivera,alex@acme.test,Backend Engineer,Developer tools for teams,Found via job board\n"
        "Beta Labs,Sam Lee,sam@beta.test,Software Engineer,Healthcare analytics,\n"
    ).encode("utf-8")
