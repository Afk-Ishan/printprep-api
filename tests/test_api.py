import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from sqlmodel import Session, SQLModel, create_engine
from sqlmodel.pool import StaticPool

from app.database import get_session
from app.main import app
from app.processor import process_print_asset


def _make_circle_png() -> bytes:
    img = Image.new("RGB", (120, 120), "white")
    draw = ImageDraw.Draw(img)
    draw.ellipse((20, 20, 100, 100), fill="black")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


@pytest.fixture(name="client")
def client_fixture():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(engine)

    def get_test_session():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_session] = get_test_session
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    SQLModel.metadata.drop_all(engine)


def test_health(client: TestClient) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_processor_inverts_and_keeps_corners_transparent() -> None:
    out_bytes, report = process_print_asset(
        _make_circle_png(),
        mode="mono_white",
        target_width_in=10.0,
        target_dpi=300,
    )
    assert report["status"] == "LOW_RES"
    out_img = Image.open(io.BytesIO(out_bytes))
    w, h = out_img.size
    assert out_img.getpixel((0, 0)) == (0, 0, 0, 0)
    assert out_img.getpixel((w // 2, h // 2)) == (255, 255, 255, 255)


def test_jobs_requires_auth(client: TestClient) -> None:
    assert client.get("/jobs").status_code == 401
    bad = client.get("/jobs", headers={"Authorization": "Bearer fake.jwt.token"})
    assert bad.status_code == 401


def test_full_flow_and_bad_file(client: TestClient) -> None:
    reg = client.post(
        "/auth/register",
        json={"username": "ishan", "password": "strongpassword123"},
    )
    assert reg.status_code == 201

    tok = client.post(
        "/auth/token",
        data={"username": "ishan", "password": "strongpassword123"},
    )
    assert tok.status_code == 200
    headers = {"Authorization": f"Bearer {tok.json()['access_token']}"}

    proc = client.post(
        "/jobs/process",
        headers=headers,
        files={"file": ("moth.png", _make_circle_png(), "image/png")},
        data={"mode": "mono_white", "target_width_in": "10"},
    )
    assert proc.status_code == 200
    assert proc.headers["content-type"] == "image/png"
    assert proc.headers["x-print-status"] == "LOW_RES"

    jobs = client.get("/jobs", headers=headers)
    assert jobs.status_code == 200
    assert len(jobs.json()) == 1

    bad = client.post(
        "/jobs/process",
        headers=headers,
        files={"file": ("notes.txt", b"not an image", "text/plain")},
    )
    assert bad.status_code == 415