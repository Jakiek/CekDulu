from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_beranda_menampilkan_form_cek() -> None:
    respons = client.get("/")
    assert respons.status_code == 200
    assert "CekDulu" in respons.text
    assert 'action="/cek"' in respons.text


def test_healthz_mengembalikan_ok() -> None:
    respons = client.get("/healthz")
    assert respons.status_code == 200
    assert respons.json() == {"status": "ok"}
