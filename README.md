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

Variabel lingkungan opsional (semuanya punya nilai bawaan):

| Variabel | Fungsi | Bawaan |
|---|---|---|
| `MODEL_PATH` | model cadangan (`joblib`), dipakai hanya jika versi aktif di DB tidak terbaca atau belum ada; tanpa model sama sekali, aplikasi tetap jalan tanpa model teks | kosong (versi terbaru di `ml/model/versi/`) |
| `DIR_VERSI_MODEL` | folder induk versi model | `ml/model/versi` |
| `METRICS_PATH` | menimpa berkas metrik untuk halaman Tentang Model | metrik versi yang sedang dipakai |
| `COOKIE_SECURE` | `1` memaksa atribut `Secure` pada cookie sesi (otomatis aktif di HTTPS) | kosong |
| `RATE_LIMIT_AKTIF` | `0` mematikan pembatas laju | `1` |
| `BASE_URL_PUBLIK` | alamat dasar tautan Bagikan, mis. `https://cekdulu.example`. Wajib jika `LINGKUNGAN=produksi` | dari header `Host` (hanya pengembangan) |
| `LINGKUNGAN` | `produksi` menolak memakai header `Host` untuk tautan Bagikan | kosong (pengembangan) |

Model teks: artefak tiap versi ada di `ml/model/versi/<versi>/{model.joblib,metrics.json}`. Versi yang
dipakai aplikasi diambil dari baris DB `versi_model.aktif` (diganti Admin di `/admin/model`); `MODEL_PATH`
hanya cadangan saat DB tidak terbaca. Lihat `ml/README.md`, bagian "Versi model".

Halaman: `/` (Cek), `/tentang-model`, `/h/<token>` (hasil bersama), `/healthz`.

## Menjalankan lint dan test

```bash
docker run --rm -v "$PWD":/src -w /src python:3.12-slim sh -c 'pip install -q -e ".[dev]" && ruff check . && ruff format --check . && pytest'
```

## Menjalankan test DB

Test di `tests/integrasi/` butuh Postgres sungguhan dan dilewati (skip) jika `DATABASE_URL_TEST` tidak diatur.

```bash
docker run -d --rm --name pg-uji -p 127.0.0.1:5433:5432 -e POSTGRES_USER=cekdulu_test -e POSTGRES_PASSWORD=cekdulu_test -e POSTGRES_DB=cekdulu_test postgres:17
DATABASE_URL_TEST=postgresql+psycopg://cekdulu_test:cekdulu_test@127.0.0.1:5433/cekdulu_test pytest tests/integrasi
docker stop pg-uji
```

Migrasi dijalankan otomatis saat container `app` menyala (`alembic upgrade head`).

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
