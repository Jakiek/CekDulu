# CekDulu

[![CI](https://github.com/Jakiek/CekDulu/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Jakiek/CekDulu/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
![Azure VM](https://img.shields.io/badge/deploy-Azure%20VM-0078D4)
![Lisensi MIT](https://img.shields.io/badge/lisensi-MIT-green)

**Cek dulu sebelum klik, balas, pindai, atau transfer.** CekDulu memeriksa pesan SMS/WA, tautan, dan gambar QR yang mencurigakan, lalu menjelaskan alasannya dengan bahasa sehari-hari.

| | |
|---|---|
| Aplikasi (Azure) | <https://reguler-kelompok-27-cd.japanwest.cloudapp.azure.com> |
| Dokumentasi (Pages) | <https://jakiek.github.io/CekDulu/> |
| Mata kuliah | Senior Project TI, DTETI UGM |
| Pengembang | Naufal Dzaky, 24/543697/TK/60341 |

<p align="center">
  <img src="docs/gambar/cek-pesan-hadiah.png" alt="Hasil cek pesan hadiah palsu: putusan Bahaya, saran tindakan, dan alasan" width="45%">
  &nbsp;
  <img src="docs/gambar/cek-tautan-apk.png" alt="Hasil cek tautan yang mengunduh APK" width="45%">
</p>

## Kenapa

IASC OJK menerima 411.055 laporan penipuan keuangan dengan kerugian Rp9 triliun (22 Nov 2024 s.d. 23 Des 2025). Dana yang berhasil diblokir jauh lebih kecil dari kerugiannya, jadi mencegah **sebelum transfer** lebih efektif daripada memulihkan. Sumber lengkap ada di [rancangan §1](docs/rancangan/CekDulu_Senpro.md).

## Fitur

| Fitur | Isi | Rubrik |
|---|---|---|
| Cek pesan | Model teks sendiri: normal, penipuan, atau promo, beserta kata pemicu dan saran | AI |
| Cek tautan | DNS, rantai redirect, TLS, umur domain, deteksi unduhan APK, semuanya lewat pelindung SSRF | Jaringan |
| Cek gambar QR | QR dan QRIS dibaca di server (proses terpisah dengan tenggat), lalu tautannya ikut dianalisis | AI + Jaringan |
| Putusan gabungan | Aman, Waspada, atau Bahaya, dengan penjelasan awam | AI |
| Bagikan | Tautan hasil singkat untuk diteruskan ke keluarga, data pribadi disamarkan | Jaringan |
| Lapor dan Admin | Laporan pengguna dimoderasi Admin, lalu masuk data latih versi model berikutnya | AI |
| Deploy | 1 VM Azure: VNet, subnet, NSG, IP statis, HTTPS otomatis (Caddy + Let's Encrypt) | Cloud + Jaringan |

## Model AI

TF-IDF kata dan karakter dengan **LinearSVC** (dipilih dari 3 kandidat lewat 5-fold CV pada data latih). Diukur pada test set terkunci (228 pesan):

| Metrik | Nilai |
|---|---|
| F1 macro | 0,922 |
| Akurasi | 0,939 |
| Recall penipuan | 0,925 (62 dari 67) |

Detail dataset, lisensi, dan keterbatasan ada di [docs/model.md](docs/model.md).

## Arsitektur

```
Internet
   │  NSG: 80 dan 443 terbuka, 22 hanya dari IP pemilik
   ▼
VM Azure Standard_B2ls_v2  (VNet 10.20.0.0/16, subnet snet-app 10.20.1.0/24)
   ├─ Caddy        :80/:443, HTTPS Let's Encrypt otomatis
   ├─ FastAPI      uvicorn, hanya di jaringan Docker internal
   │    └─ pekerja QR (OpenCV), proses terpisah
   └─ PostgreSQL   hanya di jaringan Docker internal (5432 tertutup dari luar)
```

Stack: FastAPI, Jinja2 + HTMX, PostgreSQL 17 (SQLAlchemy async, Alembic), scikit-learn, OpenCV, Docker Compose, Caddy, Azure CLI. Rincian dan tabel subnet ada di [docs/arsitektur.md](docs/arsitektur.md).

## Menjalankan di lokal

```bash
cp .env.example .env        # lalu ubah POSTGRES_PASSWORD
docker compose up --build
```

Buka <http://localhost:8000>. Saat container menyala, migrasi database dijalankan otomatis.

<details>
<summary>Variabel lingkungan opsional</summary>

| Variabel | Fungsi | Bawaan |
|---|---|---|
| `MODEL_PATH` | Model cadangan (`joblib`), hanya dipakai jika versi aktif di DB tidak terbaca | versi terbaru di `ml/model/versi/` |
| `DIR_VERSI_MODEL` | Folder induk versi model | `ml/model/versi` |
| `METRICS_PATH` | Menimpa berkas metrik untuk halaman Tentang Model | metrik versi aktif |
| `COOKIE_SECURE` | `1` memaksa cookie `Secure` (otomatis di HTTPS) | kosong |
| `RATE_LIMIT_AKTIF` | `0` mematikan pembatas laju | `1` |
| `BASE_URL_PUBLIK` | Alamat dasar tautan Bagikan; wajib jika `LINGKUNGAN=produksi` | dari header `Host` (hanya pengembangan) |
| `LINGKUNGAN` | `produksi` menolak header `Host` untuk tautan Bagikan | kosong |

Versi model yang dipakai diambil dari baris `versi_model.aktif` di DB dan diganti Admin di `/admin/model`. Lihat [ml/README.md](ml/README.md).
</details>

## Pengujian

2.186 test (unit, integrasi DB, keamanan SSRF dan unggahan, skrip infra) berjalan di GitHub Actions setiap push.

```bash
docker run --rm -v "$PWD":/src -w /src python:3.12-slim sh -c 'pip install -q -e ".[dev]" && ruff check . && ruff format --check . && pytest'
```

Test di `tests/integrasi/` butuh PostgreSQL dan dilewati jika `DATABASE_URL_TEST` tidak diatur:

```bash
docker run -d --rm --name pg-uji -p 127.0.0.1:5433:5432 -e POSTGRES_USER=cekdulu_test -e POSTGRES_PASSWORD=cekdulu_test -e POSTGRES_DB=cekdulu_test postgres:17
DATABASE_URL_TEST=postgresql+psycopg://cekdulu_test:cekdulu_test@127.0.0.1:5433/cekdulu_test pytest tests/integrasi
docker stop pg-uji
```

## Deploy ke Azure

Empat skrip di `infra/`, dijalankan berurutan: `rencana.sh` (hanya mencetak rencana), `10_jaringan.sh`, `20_vm.sh`, `30_deploy.sh`. Panduan lengkap dari nol ada di [docs/panduan-deploy.md](docs/panduan-deploy.md).

## Struktur repo

```
app/      FastAPI: routes/, services/ (klasifikasi, analisis tautan, APK, QR, QRIS, putusan, bagikan), models/, templates/
ml/       dataset dan lisensi, train.py, evaluate.py, model/versi/<versi>/ (joblib + metrics.json)
infra/    skrip Azure CLI dan cloud-init untuk VM
deploy/   compose produksi dan Caddyfile
docker/   entrypoint container
tests/    unit, integrasi, keamanan
docs/     GitHub Pages: fitur, arsitektur, ERD, model, pengujian, panduan demo dan deploy
```

## Lisensi

MIT. Lihat [LICENSE](LICENSE).
