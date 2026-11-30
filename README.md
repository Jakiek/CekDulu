# CekDulu

CekDulu adalah aplikasi web untuk memeriksa pesan (SMS/WA), tautan, dan gambar QR yang mencurigakan sebelum pengguna membalas, mengklik, memindai, atau mentransfer uang.

Status: **Fase 0: persiapan**

## Menjalankan di lokal

```bash
cp .env.example .env
# ubah POSTGRES_PASSWORD di .env
docker compose up --build
```

Lalu buka http://localhost:8000

## Menjalankan lint dan test

```bash
docker run --rm -v "$PWD":/src -w /src python:3.12-slim sh -c 'pip install -q -e ".[dev]" && ruff check . && ruff format --check . && pytest'
```

## Struktur repo

```
CekDulu/
├── app/            FastAPI: routes/, services/ (klasifikasi, analisis_url, apk, qr, qris, putusan, bersama), models/ (SQLAlchemy), templates/
├── ml/             notebooks/ (Colab), data/ (dataset + LISENSI), train.py, evaluate.py, model/ (joblib, metrics.json)
├── functions/      Azure Functions (event_ingest: HTTP; agregasi_harian: timer)
├── infra/          skrip Azure CLI atau Bicep, diagram jaringan, tabel IP dan NSG
├── tests/          unit, integrasi, keamanan (SSRF, unggahan), fixtures/ (gambar QR contoh)
├── docs/           GitHub Pages: index.md, arsitektur, FR, ERD, laporan pengujian
├── Dockerfile, docker-compose.yml, .github/workflows/ci.yml
```

## Lisensi

MIT. Lihat [LICENSE](LICENSE).
