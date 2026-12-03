---
layout: default
title: Pengujian
---

# Pengujian

Sumber: folder `tests/`, `.github/workflows/ci.yml`, `pyproject.toml`, `README.md`, `docs/STATUS.md`, dan hasil pytest terakhir yang dilaporkan orchestrator. [Kembali ke beranda](index.md).

## Hasil terakhir

Per **4 Desember 2026**: **2.186 test lulus, 7 xfail disengaja** (`pytest` di container `python:3.12-slim` dengan PostgreSQL 17, termasuk 30 test skrip infra Azure). Ruff bersih pada saat yang sama.

Test integrasi memerlukan PostgreSQL sungguhan dan dilewati (skip) bila `DATABASE_URL_TEST` tidak diatur; di CI variabel itu diatur ke container PostgreSQL 17.

Ke-7 xfail adalah batas kemampuan pembaca QR yang dicatat secara terbuka, bukan kegagalan yang disembunyikan (`tests/unit/test_gambar_qr.py`):

- foto QR **sintetis** (gambar buatan generator yang dimiringkan, dikaburkan, dan sebagainya) yang tidak terbaca OpenCV pada kondisi ekstrem yang tidak diwajibkan;
- QR sah yang mencampur segmen alfanumerik dan byte non-ASCII, yang tidak bisa didekode OpenCV (QRIS asli berisi ASCII).

## Jenis test

Jumlah di bawah adalah hitungan fungsi `def test_` per folder pada 3 Desember 2026, **sebelum** parametrisasi, sehingga lebih kecil dari 2.186 (belum termasuk `tests/unit/test_infra.py`).

| Jenis | Folder | Fungsi test | Cakupan utama |
|---|---|---|---|
| Unit | `tests/unit/` | 377 | analisis tautan, rantai redirect, deteksi APK, fitur URL, parser QRIS, pembaca gambar QR, token bagikan, penyamaran data pribadi, putusan, sesi Admin, format tanggal |
| Integrasi | `tests/integrasi/` | 307 | route dan halaman dengan PostgreSQL: skema dan migrasi, cek, QR, Bagikan, laporan, moderasi, login Admin, versi model, siklus umpan balik, migrasi berebut |
| Keamanan | `tests/keamanan/` | 192 | pelindung SSRF, unggahan gambar, pembaca QR yang tahan gambar jebakan, asal request dan CSRF, login Admin, penyamaran laporan |
| ML | `tests/ml/` | 205 | praproses (termasuk test snapshot), pipeline latih/evaluasi, pencegahan kebocoran data, set uji terpisah, versi model, test mutasi pipeline |
| Lainnya | `tests/` | 23 | halaman beranda dan tampilan (termasuk kontras warna WCAG AA yang diuji otomatis) |
| **Total** | | **1.104** | |

Beberapa test penting untuk dibaca penguji:

- `tests/keamanan/test_ssrf.py`: host yang resolve ke loopback atau IP privat, redirect ke alamat internal, DNS rebinding di tengah rantai redirect, dan klien yang mengabaikan proxy dari lingkungan.
- `tests/unit/test_apk.py`: rantai redirect berakhir di APK, server menolak HEAD, APK tanpa ekstensi (server dan rantai redirect ditiru di dalam test).
- `tests/keamanan/test_unggahan.py`: batas ukuran body unggahan (Content-Length bohong, *chunked*, potongan raksasa) dan tidak membuat berkas sementara; validasi gambar dan batas piksel ada di `tests/unit/test_gambar_qr.py`.
- `tests/keamanan/test_pembaca_qr.py`: proses pekerja pembaca QR (tenggat, gambar jebakan, pekerja dipakai ulang).
- `tests/unit/test_qris.py`: QRIS dengan CRC benar dan salah.
- `tests/ml/`: pencegahan kebocoran data (test set tidak masuk latih) dan test yang ditulis agar gagal bila salah satu dari enam mutasi pipeline dimasukkan (`test_mutasi.py`).

Gambar QR untuk test dibuat dengan library `qrcode` di dalam kode test (bukan berkas gambar di repo).

## CI (GitHub Actions)

Berkas: `.github/workflows/ci.yml`. Berjalan pada setiap push dan pada pull request ke `main`.

| Job | Langkah |
|---|---|
| `uji` | PostgreSQL 17 sebagai service; `pip install -e ".[dev]"`; `ruff check`; `ruff format --check`; `pytest --cov=app --cov-report=term-missing` |
| `build` | (setelah `uji`) `docker build` untuk memastikan image bisa dibuat |

Status: CI pertama di repo baru hijau pada 3 Desember 2026 (job `uji` dan `build` lulus; `docs/STATUS.md`). Peringatan: `actions/checkout@v4` dan `actions/setup-python@v5` memakai Node.js 20 yang sudah usang.

**Belum ada di CI** (padahal ada di rancangan §10): evaluasi model dengan ambang F1 (`evaluate.py` gagal bila F1 turun), push image ke GHCR, dan **batas minimal coverage** (coverage dilaporkan tetapi tidak ada ambang yang menggagalkan CI).

## Yang belum diuji

- **Foto QR nyata dari HP.** Semua test QR memakai gambar buatan generator; uji 10 sampai 20 foto nyata belum dilakukan (butuh pemilik). Akurasi baca QR dari foto miring atau buram belum diketahui.
- **Uji pengguna.** Belum ada; tidak ada wawancara atau survei.
- **Deploy di Azure.** Belum di-deploy, jadi belum ada uji dari Internet terhadap IP publik VM, belum ada bukti bahwa hanya port 80/443 (dan 22 dari IP pemilik) yang terbuka, dan belum ada uji data bertahan setelah VM di-restart.
- **Load test dan ketahanan.** Belum ada pengukuran latensi p95, throughput, atau efek rate limit. Konstanta pekerja QR (jumlah pekerja, antrean, batas memori) belum diukur di VM kecil.
- **Dua VM sungguhan.** Kode disiapkan untuk multi-VM, tetapi tidak pernah dijalankan dengan dua VM.
- **Pratinjau WhatsApp.** Format `wa.me` dan kartu Open Graph di WA belum diverifikasi.
- **Sumber data eksternal.** Ketersediaan RDAP untuk domain `.id` dan syarat API Google Safe Browsing belum diperiksa.
- **Pesan dunia nyata.** Model dievaluasi pada dataset 2018 dan set modus baru buatan sendiri, bukan pada pesan WhatsApp nyata.
- **Dashboard statistik.** Belum ada (Fase 7), jadi tidak ada yang diuji.
- **Pengelompokan ISO/IEC 25010** (functional suitability, performance efficiency, security) untuk laporan pengujian akhir belum disusun.
