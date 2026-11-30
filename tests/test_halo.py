from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_beranda_memuat_halo() -> None:
    respons = client.get("/")
    assert respons.status_code == 200
    assert "Halo" in respons.text


def test_healthz_mengembalikan_ok() -> None:
    respons = client.get("/healthz")
    assert respons.status_code == 200
    assert respons.json() == {"status": "ok"}
