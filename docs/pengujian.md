---
layout: default
title: Pengujian
---

# Pengujian

Sumber: folder `tests/`, `tests/beban/`, `.github/workflows/ci.yml`, `pyproject.toml`, `README.md`, [Progres](progres.md), dan hasil pytest terakhir. [Kembali ke beranda](index.md).

## Hasil terakhir

Per **4 Desember 2026**: **2.546 test lulus, 5 skip, 7 xfail disengaja** (2.558 test terkumpul oleh `pytest --collect-only`). Dijalankan di container `python:3.12-slim` dengan PostgreSQL 17, setelah test skrip infra Run Command ditambahkan. Ruff bersih. Coverage `app/`: **TOTAL 93%**. Lima skip adalah test infra yang butuh Docker atau modul `jmespath` di dalam container uji; test itu lulus di host.

Test integrasi memerlukan PostgreSQL sungguhan dan dilewati (skip) bila `DATABASE_URL_TEST` tidak diatur; di CI variabel itu diatur ke container PostgreSQL 17.

Ke-7 xfail adalah batas kemampuan pembaca QR yang dicatat secara terbuka, bukan kegagalan yang disembunyikan. Keduanya memakai `pytest.xfail` di `tests/unit/test_gambar_qr.py` (satu di `test_qr_pada_foto_sintetis`, satu di `test_qr_unikode_panjang_campur_mode_keterbatasan_opencv`):

- foto QR **sintetis** (gambar buatan generator yang dimiringkan, dikaburkan, dan sebagainya) yang tidak terbaca OpenCV pada kondisi ekstrem yang tidak diwajibkan;
- QR sah yang mencampur segmen alfanumerik dan byte non-ASCII, yang tidak bisa didekode OpenCV (QRIS asli berisi ASCII).

Ketujuh xfail berasal dari `tests/unit/test_gambar_qr.py` dan semuanya menandai batas kemampuan pembaca QR, bukan kegagalan. Ada dua kasus: foto sintetis buram/miring yang tidak wajib terbaca (`test_qr_pada_foto_sintetis`), dan QR yang mencampur segmen alfanumerik dengan byte non-ASCII, yang tidak bisa didekode OpenCV (`test_qr_unikode_panjang_campur_mode_keterbatasan_opencv`; QRIS asli berisi ASCII).

## Jenis test

Jumlah di bawah adalah test terkumpul per folder (sudah termasuk parametrisasi) pada 4 Desember 2026; totalnya 2.558 = 2.546 lulus + 5 skip + 7 xfail.

| Jenis | Folder | Test | Cakupan utama |
|---|---|---|---|
| Unit | `tests/unit/` | 1.047 | analisis tautan, rantai redirect, deteksi APK, fitur URL, parser QRIS, pembaca gambar QR, token bagikan, penyamaran data pribadi, putusan, sesi Admin, statistik, skrip infra |
| Integrasi | `tests/integrasi/` | 366 | route dan halaman dengan PostgreSQL: skema dan migrasi, cek, QR, Bagikan, laporan, moderasi, login Admin, versi model, siklus umpan balik, migrasi berebut, statistik |
| Keamanan | `tests/keamanan/` | 435 | pelindung SSRF, unggahan gambar, pembaca QR tahan gambar jebakan, asal request dan CSRF, login Admin, penyamaran laporan, SSRF jalur statistik |
| ML | `tests/ml/` | 508 | praproses (termasuk snapshot), pipeline latih/evaluasi, pencegahan kebocoran data, set uji terpisah, versi model, test mutasi pipeline |
| Azure Function | `tests/functions/` | 139 | validasi event, agregasi, handler Function |
| Lainnya | `tests/` | 63 | halaman beranda dan tampilan (termasuk kontras warna WCAG AA) |
| **Total** | | **2.558** | |

Beberapa test penting untuk dibaca penguji:

- `tests/keamanan/test_ssrf.py`: host yang resolve ke loopback atau IP privat, redirect ke alamat internal, DNS rebinding di tengah rantai redirect, dan klien yang mengabaikan proxy dari lingkungan.
- `tests/unit/test_apk.py`: rantai redirect berakhir di APK, server menolak HEAD, APK tanpa ekstensi (server dan rantai redirect ditiru di dalam test).
- `tests/keamanan/test_unggahan.py`: batas ukuran body unggahan (Content-Length bohong, *chunked*, potongan raksasa) dan tidak membuat berkas sementara; validasi gambar dan batas piksel ada di `tests/unit/test_gambar_qr.py`.
- `tests/keamanan/test_pembaca_qr.py`: proses pekerja pembaca QR (tenggat, gambar jebakan, pekerja dipakai ulang).
- `tests/unit/test_qris.py`: QRIS dengan CRC benar dan salah.
- `tests/ml/`: pencegahan kebocoran data (test set tidak masuk latih) dan test yang ditulis agar gagal bila salah satu dari enam mutasi pipeline dimasukkan (`test_mutasi.py`).

Gambar QR untuk test dibuat dengan library `qrcode` di dalam kode test (bukan berkas gambar di repo).

## Pengujian menurut ISO/IEC 25010

Tiga karakteristik yang dipilih rancangan §11 Fase 8. Bukti berupa berkas di repo atau catatan uji di [Progres](progres.md). Sel hasil hanya memuat angka yang ada di bukti itu.

### 1. Functional suitability

| Subkarakteristik | Cara uji | Bukti | Hasil |
|---|---|---|---|
| Functional completeness | Test route dan layanan untuk tiap fitur rancangan: cek teks, cek tautan, cek QR/QRIS, Bagikan, laporan, riwayat, edukasi, Admin dan versi model, statistik | `tests/integrasi/` (366), `tests/unit/` (1.047), `tests/functions/` (139), `tests/test_*.py` (63) | Lulus pada run 4 Des 2026 (2.546 lulus, 5 skip, 7 xfail) |
| Functional correctness: logika putusan | Test unit parser QRIS (CRC benar/salah), deteksi APK, putusan, rantai redirect, fitur URL | `tests/unit/test_qris.py`, `test_apk.py`, `test_putusan.py`, `test_rantai.py`, `test_fitur_url.py` | Lulus |
| Functional correctness: praproses dan pipeline model | Test snapshot praproses, pencegahan kebocoran data, test set terpisah, test mutasi pipeline | `tests/ml/` (508) | Lulus |
| Functional correctness: mutu model | Evaluasi pada test set terkunci 228 pesan (dikunci 2 Des 2026) dan set modus baru 70 pesan | `docs/model.md`, `ml/model/versi/20261203-4fc3f148/metrics.json` | Model aktif: akurasi 0,939, F1 macro 0,922, penipuan tertangkap 62 dari 67. Set modus baru: recall penipuan 0,956 (43 dari 45), akurasi 0,871 |
| Functional correctness: pembaca QR | Gambar QR buatan generator (bersih dan foto sintetis) | `tests/unit/test_gambar_qr.py`, `tests/integrasi/test_cek_qr.py` | Lulus, kecuali 7 xfail (batas OpenCV, lihat di atas) |
| Functional appropriateness (uji di lingkungan nyata) | Cek teks dan QR di VM Azure; cek pesan 09.10 UTC muncul di `/statistik` 09.20 UTC (total 1 jadi 2); smoke test Function: tanpa kunci 401, event sah 201, field asing 400, baca 200 | [Progres](progres.md) | Lulus (dicatat di STATUS) |
| Cek lewat browser | Penjelajahan manual di browser lokal | [Progres](progres.md) | Menemukan 2 bug yang lolos test: penyedia model menerima fungsi `pabrik_sesi` alih-alih sesi (versi aktif tidak terbaca dari DB), dan login Admin 403 karena `Origin: null`. Keduanya diperbaiki dan diberi test regresi |

**Keterbatasan mutu model** (dari `docs/model.md`):

- 7 dari 25 pesan sah pada set modus baru keliru dianggap penipuan (5 dari 15 normal, 2 dari 10 promo): pengguna bisa melihat peringatan pada pesan sah.
- Set uji modus baru kecil (70 pesan) dan ditulis oleh pihak yang sama dengan contoh latih modus itu, jadi angkanya cenderung optimistis.
- Pada test set 2018, F1 macro model aktif (0,922) lebih rendah dari model pertama (0,935); model kedua dipilih atas keputusan pemilik karena recall modus baru naik dari 0,356 ke 0,956.
- Dataset berasal dari 2018 (SMS); belum diuji pada pesan WhatsApp nyata.
- Foto QR nyata dari HP: **belum** diuji. Akurasi baca QR dari foto miring atau buram belum diketahui.

### 2. Performance efficiency

| Subkarakteristik | Cara uji | Bukti | Hasil |
|---|---|---|---|
| Time behaviour (baseline) | `GET /healthz` dan `GET /`, 300 permintaan, konkurensi 10, ke VM Azure (4 Des 2026) | `tests/beban/hasil-vm-20261204.json`, skrip `tests/beban/uji_beban.py` | `/healthz`: p50 98,5 ms, p95 144,1 ms. `/`: p50 101,4 ms, p95 182,0 ms. Semua 200 |
| Time behaviour (`POST /cek`) | Satu klien, konkurensi 1, pesan tanpa tautan | idem | Dari 283 permintaan, 10 berstatus 200: p50 119,1 ms, p95 318,9 ms (hanya respons 200) |
| Pembatas laju | Menembak `POST /cek` sampai 429 | idem, `tests/beban/README.md` | 429 pada permintaan ke-11, `Retry-After` 59 detik (batas 10 per 60 detik per IP) |
| Capacity (kapasitas `/cek`) | Konkurensi 5, 10, 20 | idem | **Belum terukur**: semua permintaan dari satu IP sehingga hampir semuanya 429 (konkurensi 5, 10, dan 20: 100% 429). Itu bukti pembatas bekerja, bukan kapasitas maksimum |
| Capacity (pekerja QR) | Konstanta pekerja (jumlah, antrean, batas memori) | [Progres](progres.md) | **Belum** diukur di VM; nilainya ditetapkan saat implementasi |
| Resource utilization | CPU dan memori VM (2 vCPU, 3,8 GiB) saat beban `GET /healthz` dan `GET /` konkurensi 40 (±286–330 req/s), sampel `docker stats` + `top` tiap ±3 detik lewat Run Command, 5 Des 2026 | `tests/beban/hasil-vm-20261205-cpu.json` | Puncak per container (100% = 1 inti): app 54%, Caddy 22%, PostgreSQL 7%. Idle VM terendah 22,7%. Memori terpakai VM maks 981 MB dari 3.905 MB; app maks 205 MiB. `POST /cek` tidak bisa dibebani dari satu IP (rate limit), jadi beban model teks belum terukur. Disk tidak diukur |
| Pemulihan | VM di-reboot | [Progres](progres.md) | Hidup lagi 31 detik, data utuh |

Catatan: latensi VM mencakup jaringan dari lokasi penguji ke japanwest, bukan hanya waktu server. Angka dibaca apa adanya dari JSON; tidak ada target latensi yang ditetapkan, sehingga tidak ada penilaian lulus/gagal terhadap target.

### 3. Security

| Subkarakteristik | Cara uji | Bukti | Hasil |
|---|---|---|---|
| Confidentiality: SSRF | Host yang resolve ke loopback/IP privat, redirect ke alamat internal, DNS rebinding, klien mengabaikan proxy; juga untuk jalur statistik | `tests/keamanan/test_ssrf.py` (163), `test_statistik_ssrf.py` (50) | Lulus |
| Confidentiality: data pribadi | Penyamaran data pribadi pada laporan dan data latih; token bagikan | `tests/unit/test_privasi.py` (120), `test_privasi_model.py`, `test_bersama_token.py`, `tests/keamanan/test_laporan_keamanan.py` (53) | Lulus |
| Confidentiality: paparan jaringan | Cek dari luar VM Azure | [Progres](progres.md) | Port 5432 dan 8000 tertutup |
| Confidentiality: transport | HTTPS di VM | [Progres](progres.md) | Sertifikat Let's Encrypt aktif; HTTP dialihkan dengan 308 |
| Integrity: input dan unggahan | Content-Length bohong, *chunked*, potongan raksasa, batas piksel, tanpa berkas sementara | `tests/keamanan/test_unggahan.py` (38), `tests/unit/test_gambar_qr.py` | Lulus |
| Integrity: CSRF dan asal request | Cek `Origin` dan token CSRF | `tests/keamanan/test_asal_keamanan.py` (25), `tests/unit/test_keamanan_http.py` | Lulus |
| Integrity: data statistik | Validasi event Function (field asing, tipe) | `tests/functions/test_validasi.py` (114); smoke test di Azure | Lulus; field asing 400 |
| Integrity: pipeline model | Test set tidak bocor ke data latih; mutasi pipeline membuat test gagal | `tests/ml/test_hanya_latih.py`, `test_uji_terpisah.py`, `test_mutasi.py` | Lulus |
| Authenticity | Login Admin (argon2id, cookie HMAC), sesi, kunci Function | `tests/keamanan/test_admin_keamanan.py` (75), `tests/unit/test_admin_sesi.py`, `tests/unit/test_cookie_aman.py`; smoke test Function | Lulus; Function tanpa kunci 401 |
| Accountability | Moderasi dan riwayat versi model (siapa mengaktifkan apa) | `tests/integrasi/test_moderasi.py`, `test_versi_model.py`, `test_admin_model.py` | Lulus. Aksi Admin dicatat di log aplikasi, bukan di tabel audit terpisah: login berhasil/gagal beserta IP, POST yang ditolak karena CSRF/Origin, aktivasi versi yang ditolak tanpa konfirmasi, dan penolakan laporan (`app/routes/admin.py`, `admin_model.py`, `admin_moderasi.py`). Isi log ini tidak diuji otomatis. |
| Non-repudiation / kerentanan umum | Pemindaian kerentanan otomatis (pemindai pihak ketiga) | -- | **Belum** dilakukan |

### Stabilitas test

Test flaky pekerja QR `test_anak_yang_sibuk_ikut_mati_saat_induk_mati_mendadak` gagal di CI `main` dengan `ProcessLookupError` (anak lenyap di antara `open` dan `read` `/proc/<pid>/stat`). Diperbaiki di commit `0a331ea` dengan menganggap `ProcessLookupError` sebagai anak sudah mati.

## Risiko sisa

Dicatat juga di [Progres](progres.md) dan diterima sadar:

- Pekerja pembaca QR **bukan sandbox**: berjalan dengan uid yang sama dengan induk.
- **Gambar jebakan** menahan satu pekerja sampai 5 detik; beberapa IP sekaligus bisa membuat fitur QR 503.
- Konstanta pekerja QR (`MAKS_DEKODE_BERSAMAAN`, `MAKS_ANTREAN`, dan lainnya) belum diukur di VM.
- Kapasitas `/cek` di VM belum terukur karena uji beban berasal dari satu IP.
- `starlette._utils.get_route_path` adalah API privat; dijaga oleh test.
- Model memberi peringatan keliru pada sebagian pesan sah (7 dari 25 pada set modus baru) dan belum dievaluasi pada pesan WhatsApp nyata.
- Belum ada batas minimal coverage dan evaluasi F1 di CI (lihat bagian CI).

## CI (GitHub Actions)

Berkas: `.github/workflows/ci.yml`. Berjalan pada setiap push dan pada pull request ke `main`.

| Job | Langkah |
|---|---|
| `uji` | PostgreSQL 17 sebagai service; `pip install -e ".[dev]"`; `ruff check`; `ruff format --check`; `pytest --cov=app --cov-report=term-missing` |
| `build` | (setelah `uji`) `docker build` untuk memastikan image bisa dibuat |

Status: CI pertama di repo baru hijau pada 3 Desember 2026 (job `uji` dan `build` lulus). Peringatan: `actions/checkout@v4` dan `actions/setup-python@v5` memakai Node.js 20 yang sudah usang.

**Ambang coverage:** sejak 5 Des 2026 CI gagal bila coverage `app/` di bawah 90% (`[tool.coverage.report] fail_under` di `pyproject.toml`; coverage saat itu 93%). Push image ke GHCR sudah berjalan pada push ke `main`.

**Belum ada di CI** (padahal ada di rancangan §10): evaluasi model dengan ambang F1 (`evaluate.py` gagal bila F1 turun).

## Yang belum diuji

- **Foto QR nyata dari HP.** Semua test QR memakai gambar buatan generator; uji 10 sampai 20 foto nyata belum dilakukan (butuh pemilik).
- **Uji manual dari HP lewat data seluler.** Belum dilakukan.
- **Uji pengguna.** Belum dijalankan. Protokolnya (tugas, waktu, pemahaman hasil, SUS, etika) ada di [Uji pengguna](uji-pengguna.md).
- **Kapasitas dan beban.** Kapasitas `/cek` di VM belum terukur (satu IP kena pembatas), begitu juga pemakaian CPU/memori dan konstanta pekerja QR di VM kecil.
- **Dua VM sungguhan.** Kode disiapkan untuk multi-VM, tetapi tidak pernah dijalankan dengan dua VM.
- **Pratinjau WhatsApp.** Format `wa.me` dan kartu Open Graph di WA belum diverifikasi.
- **Sumber data eksternal.** Ketersediaan RDAP untuk domain `.id` dan syarat API Google Safe Browsing belum diperiksa.
- **Pesan dunia nyata.** Model dievaluasi pada dataset 2018 dan set modus baru buatan sendiri, bukan pada pesan WhatsApp nyata.
