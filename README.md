# CekDulu

**Cek dulu sebelum klik, balas, pindai, atau transfer.** CekDulu memeriksa pesan SMS/WA, tautan, dan gambar QR yang mencurigakan, lalu menjelaskan alasannya dengan bahasa sehari-hari.

[![CI](https://github.com/Jakiek/CekDulu/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Jakiek/CekDulu/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue)
![Azure VM](https://img.shields.io/badge/deploy-Azure%20VM-0078D4)
![Lisensi MIT](https://img.shields.io/badge/lisensi-MIT-green)

- **Aplikasi (Azure):** <https://reguler-kelompok-27-cd.japanwest.cloudapp.azure.com/>
- **Dokumentasi (GitHub Pages):** <https://jakiek.github.io/CekDulu/>

Proyek akhir Senior Project TI, DTETI UGM. Pengembang: Naufal Dzaky, 24/543697/TK/60431.

<p align="center">
  <img src="docs/gambar/cek-pesan-hadiah.png" alt="Hasil cek pesan hadiah palsu: putusan Bahaya, saran tindakan, dan alasan" width="45%">
  &nbsp;
  <img src="docs/gambar/cek-tautan-apk-jaringan.png" alt="Hasil cek pesan undangan: tautan dialihkan lalu terdeteksi mengunduh APK lewat header jaringan, putusan Bahaya" width="45%">
</p>
<p align="center">
  <img src="docs/gambar/beranda-hp.png" alt="Beranda CekDulu di layar HP" width="24%">
  &nbsp;
  <img src="docs/gambar/qris-hp.png" alt="Hasil pindai QRIS di HP: nama merchant dan kota, dengan pesan untuk mencocokkan toko" width="24%">
</p>

---

## Daftar isi

1. [Masalah yang diselesaikan](#1-masalah-yang-diselesaikan)
2. [Tujuan, target, dan hasil](#2-tujuan-target-dan-hasil)
3. [Fitur](#3-fitur)
4. [Cara kerja AI](#4-cara-kerja-ai)
5. [Arsitektur dan teknologi](#5-arsitektur-dan-teknologi)
6. [Menjalankan di komputer sendiri](#6-menjalankan-di-komputer-sendiri)
7. [Pengujian](#7-pengujian)
8. [Deploy dan update versi](#8-deploy-dan-update-versi)
9. [Struktur repo](#9-struktur-repo)
10. [Keamanan dan privasi](#10-keamanan-dan-privasi)
11. [Status dan rencana](#11-status-dan-rencana)
12. [Tautan](#12-tautan)

---

## 1. Masalah yang diselesaikan

- Indonesia Anti-Scam Centre (IASC) OJK menerima **411.055 laporan penipuan keuangan** dengan kerugian **Rp9 triliun** dari 22 Nov 2024 sampai 23 Des 2025 ([Bisnis, Jan 2026](https://finansial.bisnis.com/read/20260112/90/1943681/iasc-ojk-terima-ratusan-ribu-laporan-penipuan-sektor-keuangan-kerugian-capai-rp9-triliun)).
- OJK mencatat sekitar 1.000 laporan masuk setiap hari ([Bisnis, Okt 2025](https://finansial.bisnis.com/read/20251031/563/1925042/ojk-1000-laporan-penipuan-keuangan-masuk-per-hari)).
- Dana yang berhasil diblokir jauh lebih kecil dari kerugiannya. Contoh: Rp386,5 miliar diblokir dari kerugian Rp7,8 triliun ([Bisnis, Nov 2025](https://finansial.bisnis.com/read/20251115/90/1929050/ojk-total-kerugian-akibat-penipuan-di-sektor-keuangan-tembus-rp78-triliun)).

Jadi mencegah **sebelum transfer** jauh lebih efektif daripada memulihkan. Pengguna sasaran adalah mahasiswa dan keluarganya: orang tua sering menjadi sasaran, dan anak sering menjadi "tempat bertanya". Data resmi jumlah kasus modus APK dan QRIS palsu belum ditemukan (placeholder di [rancangan §1](docs/rancangan/CekDulu_Senpro.md)). Pesaing dan celah yang diisi CekDulu ada di bagian yang sama.

## 2. Tujuan, target, dan hasil

Target metrik **sengaja belum ditetapkan** (rancangan §4: tidak menjanjikan angka sebelum ada eksperimen). Kolom hasil hanya memuat angka yang benar-benar diukur; sumbernya di kolom terakhir.

| Tujuan | Target | Hasil | Sumber |
|---|---|---|---|
| Model teks membedakan normal, penipuan, promo | Belum ditetapkan | Test set terkunci (228 pesan): akurasi 0,939, F1 macro 0,922, penipuan tertangkap 62 dari 67 | `ml/model/versi/20261203-4fc3f148/metrics.json`, [docs/model.md](docs/model.md) |
| Model mengenali modus baru (APK, QRIS, judi online) | Belum ditetapkan | Set uji terpisah (70 pesan buatan sendiri): recall penipuan 0,956 (43 dari 45), akurasi 0,871 | `metrics.json` (`uji_terpisah`), [docs/model.md](docs/model.md) |
| Analisis tautan aman dari SSRF dan mendeteksi APK | Semua test keamanan dan APK lulus (DoD Fase 2) | Terpenuhi; test di `tests/keamanan/` dan `tests/unit/test_apk.py` | rancangan §11, [docs/pengujian.md](docs/pengujian.md) |
| Aplikasi hidup di Azure dengan HTTPS dan hanya Caddy yang membuka port | Aplikasi dapat diakses, DB tidak terjangkau dari luar (DoD Fase 4) | Aplikasi aktif di alamat di atas; port DB tertutup dan tahan reboot (diverifikasi 4 Des 2026) | [docs/panduan-demo.md](docs/panduan-demo.md) |
| Statistik anonim lewat Function dan Cosmos DB | Setiap cek muncul di dashboard setelah agregasi (DoD Fase 7) | Terbukti 4 Des 2026: satu cek pukul 09.10 UTC, `/statistik` naik dari 1 ke 2 pemeriksaan pukul 09.20 UTC | rancangan §11 |
| Latensi dan throughput | Belum ditetapkan | Ke VM Azure (4 Des 2026, konkurensi 10, 300 permintaan, semua 200): `GET /` p95 182,0 ms (86,5 req/s); `GET /healthz` p95 144,1 ms. `POST /cek` yang lolos pembatas (10 respons 200): p95 318,9 ms. Latensi mencakup jaringan dari lokasi penguji ke japanwest | `tests/beban/hasil-vm-20261204.json` |
| Pembatas laju bekerja | `POST /cek` 10 per 60 detik per IP | Permintaan ke-11 dari satu IP menerima 429 dengan `Retry-After: 59` | `tests/beban/hasil-vm-20261204.json` |
| Kapasitas maksimum VM | Belum ditetapkan | **Belum diukur.** Semua klien uji berasal dari satu IP, jadi 429 pada beban tinggi menunjukkan pembatas, bukan kapasitas | `tests/beban/README.md` |
| Kualitas kode | CI hijau | 2.546 test lulus, 7 xfail disengaja, 5 skip (4 Des 2026, di container Python 3.12 dengan PostgreSQL 17) | hasil `pytest`, [docs/pengujian.md](docs/pengujian.md) |
| Baca QR dari foto HP | Belum ditetapkan | **Belum diukur.** Test memakai gambar buatan generator; uji foto nyata belum dilakukan | [docs/progres.md](docs/progres.md) |
| Uji pengguna | Belum ditetapkan | **Belum dijalankan**; protokol 3–5 peserta dengan tugas dan SUS sudah disiapkan | [docs/uji-pengguna.md](docs/uji-pengguna.md) |

Peringatan jujur: test set utama berasal dari dataset 2018 dan sudah dievaluasi 3 kali; 9 dari 228 pesannya mirip data latih (kosinus TF-IDF karakter 0,9 atau lebih), jadi metrik di atas bisa sedikit optimistis ([docs/model.md](docs/model.md)).

## 3. Fitur

Kode fitur mengikuti [rancangan §2](docs/rancangan/CekDulu_Senpro.md). Centang mengikuti §11 rancangan.

**Wajib**

| # | Fitur | Status |
|---|---|---|
| W1 | Cek pesan: label, tingkat keyakinan, kata pemicu, saran tindakan | Selesai |
| W2 | Cek tautan: DNS, rantai redirect, TLS, umur domain (RDAP), fitur URL, deteksi unduhan APK | Selesai |
| W3 | Putusan gabungan (Aman, Waspada, Bahaya) dengan penjelasan awam; APK langsung Bahaya | Selesai |
| W4 | Lapor pesan dengan persetujuan dan moderasi Admin | Selesai |
| W5 | Deploy di Azure (VNet, subnet, NSG, IP statis, HTTPS) | Selesai untuk 1 VM; multi-VM dan load balancer baru rencana |
| W6 | CI GitHub Actions: lint, test, build image, push ke GHCR | Selesai (evaluasi model dengan ambang F1 belum ada di CI) |

**Nilai plus**

| # | Fitur | Status |
|---|---|---|
| P1 | Halaman Tentang Model (metrik, confusion matrix, versi) | Selesai |
| P2 | Statistik anonim `/statistik` (Azure Function + Cosmos DB) | Selesai, terbukti di Azure |
| P3 | Siklus umpan balik: laporan disetujui, latih ulang, bandingkan, aktifkan | Selesai; alur diuji ujung ke ujung, belum ada pelatihan ulang dengan laporan sungguhan |
| P4 | Halaman Edukasi modus penipuan | Selesai |
| P5 | Docker dan docker-compose, image di GHCR | Selesai |
| P6 | Load test dan health check | Load test ke VM selesai (lihat bagian 2); LB dua VM belum |
| P7 | Indikasi promosi judi online pada tautan | Deteksi pada tautan belum dikerjakan (prioritas terendah di rancangan); judi online hanya dibahas di Edukasi dan ada di data latih |
| P8 | Riwayat cek per browser tanpa akun | Selesai |
| P9 | Cek gambar QR dan parser QRIS (merchant, kota, cek CRC) | Selesai; foto QR nyata dari HP belum diuji |
| P10 | Bagikan ke keluarga: tautan `/h/<token>`, 7 hari, tombol WA, Open Graph | Selesai; pratinjau di WhatsApp belum diverifikasi |

Sengaja tidak dikerjakan: aplikasi mobile atau ekstensi, model deep learning, penjelasan memakai LLM, Kubernetes, dan login pengguna umum (rancangan §2C).

## 4. Cara kerja AI

```mermaid
flowchart TD
    A["Pesan, tautan, atau gambar QR"] --> Q{"Gambar QR?"}
    Q -- ya --> QR["Baca QR di proses pekerja OpenCV, QRIS diurai"]
    QR --> T
    Q -- tidak --> T["Teks pesan"]
    T --> P["Praproses: huruf kecil, URL, nomor telepon, dan angka jadi token"]
    P --> F["TF-IDF kata 1-2 gram + karakter 3-5 gram"]
    F --> M["LinearSVC terkalibrasi: normal, penipuan, promo"]
    M --> E["Kata pemicu dari kontribusi koefisien"]
    T --> U["Ekstrak URL"]
    U --> N["Pelindung SSRF, lalu DNS, redirect, TLS, umur domain"]
    N --> R["Aturan: deteksi APK, fitur URL"]
    M --> V["Putusan gabungan: Aman, Waspada, Bahaya"]
    R --> V
    V --> X["Penjelasan bahasa awam dan saran tindakan"]
    E --> X
```

Siklus umpan balik (P3):

```mermaid
flowchart LR
    L["Pengguna melapor, dengan persetujuan dan penyamaran data"] --> D["Admin moderasi"]
    D --> S["Disetujui: masuk data_latih_tambahan"]
    S --> TR["ml.train: latih versi baru"]
    TR --> B["Bandingkan dengan versi aktif pada test set"]
    B --> AK["Admin aktifkan di /admin/model"]
    AK --> W["Semua VM mengikuti versi aktif dalam 15 detik"]
```

Penjelasan teknis: pemilihan dari 3 kandidat (Multinomial NB, Logistic Regression, LinearSVC) memakai 5-fold CV hanya pada data latih; LinearSVC terpilih untuk kedua versi model. Test set dikunci sebelum eksperimen dan hanya disimpan sebagai hash. Detail dataset, lisensi (CC BY-SA 4.0), dan keterbatasan ada di [docs/model.md](docs/model.md) dan [ml/README.md](ml/README.md).

## 5. Arsitektur dan teknologi

### Per lapisan

| Lapisan | Isi |
|---|---|
| Jaringan | VNet `10.20.0.0/16`, subnet `snet-app` `10.20.1.0/24`, NSG di subnet dan NIC, IP publik statis dengan DNS `<label>.japanwest.cloudapp.azure.com`. Hanya 80/443 terbuka; **port 22 tertutup**. Di dalam produk: analisis DNS, redirect, TLS, RDAP, dan pelindung SSRF |
| Cloud | Satu VM Ubuntu 24.04 `Standard_B2ls_v2` di japanwest, Docker Compose (Caddy, aplikasi, PostgreSQL), image dari GHCR. Fase 7: Azure Function (Flex Consumption) dan Cosmos DB serverless |
| Aplikasi | FastAPI, Jinja2 + HTMX, uvicorn di belakang Caddy (HTTPS Let's Encrypt otomatis, batas body, `X-Forwarded-For` ditimpa) |
| Data | PostgreSQL 17 (SQLAlchemy async, Alembic) di jaringan Docker internal dengan volume persisten; Cosmos DB untuk event dan statistik anonim |
| AI | scikit-learn: TF-IDF + LinearSVC terkalibrasi; OpenCV untuk baca QR; versi model terdaftar di DB |

### Diagram jaringan

```mermaid
flowchart TD
    I(("Internet")) -- "HTTP/HTTPS 80/443" --> NSG["NSG reguler-kelompok-27-CD-nsg"]
    NSG --> VM
    subgraph VNET["VNet 10.20.0.0/16, subnet snet-app 10.20.1.0/24"]
        subgraph VM["VM Ubuntu, Docker Compose"]
            C["Caddy 80/443"] --> APP["FastAPI :8000, jaringan Docker internal"]
            APP --> DB[("PostgreSQL :5432, jaringan Docker internal")]
        end
    end
    APP -- "event anonim, kunci fungsi" --> FN["Azure Function (Flex Consumption)"]
    FN --> CO[("Cosmos DB serverless")]
    ADM["Pemilik atau asprak"] -. "Azure Run Command lewat Azure Resource Manager, bukan port 22" .-> VM
```

### Kenapa satu VM

Langganan lab hanya mengizinkan 1 VM, jadi deploy diturunkan ke satu VM (keputusan pemilik 3 Des 2026). Topologi multi-VM (load balancer Standard, `snet-web`, `snet-data`, `snet-mgmt` dengan jump host) tetap menjadi **rencana pengembangan** yang belum di-deploy. Kodenya sudah siap: semua status (hasil bersama, sesi Admin, versi model aktif) ada di PostgreSQL, bukan di memori VM; migrasi dan aktivasi model memakai *advisory lock*. Jadi pindah ke multi-VM hanya mengubah infrastruktur. Rincian dan tabel subnetting ada di [docs/arsitektur.md](docs/arsitektur.md).

### Pengelolaan VM tanpa port 22

Deploy, pembuatan akun Admin, dan pemeriksaan log berjalan lewat **Azure Run Command** (`az vm run-command`), yang melewati Azure Resource Manager, bukan jaringan ke VM. Aksesnya dikendalikan akun Azure (Entra ID dan RBAC), bukan IP, dan setiap perintah tercatat di Activity Log. Untuk debug interaktif, `infra/15_ssh.sh buka` membuka port 22 sementara hanya untuk IP pemanggil, dan `infra/15_ssh.sh tutup` menghapusnya (rancangan §3).

### Fase 7: statistik

Setiap cek mengirim event anonim (tanpa isi pesan) ke Azure Function `event_ingest`, yang menyimpannya ke Cosmos DB. Fungsi timer `agregasi_harian` berjalan tiap 10 menit, dan `statistik_baca` melayani halaman `/statistik` (28 hari terakhir). Detail: [functions/README.md](functions/README.md).

## 6. Menjalankan di komputer sendiri

Python di Mac pemilik bukan 3.12, jadi pengembangan berjalan di container `python:3.12-slim` atau virtualenv 3.12.

```bash
cp .env.example .env        # lalu ubah POSTGRES_PASSWORD
docker compose up --build
```

Buka <http://localhost:8000>. Migrasi database dijalankan otomatis saat container menyala. Isi `KUNCI_SESI_ADMIN` di `.env` untuk menyalakan fitur Admin (kosong berarti `/admin` menjawab 404); `STATISTIK_*` kosong berarti halaman statistik mati.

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

## 7. Pengujian

| Jenis | Perintah | Catatan |
|---|---|---|
| Lint dan format | `ruff check .` lalu `ruff format --check .` | Dijalankan di CI |
| Semua test (unit, keamanan, ML, function) | `pytest` | Test integrasi dilewati jika `DATABASE_URL_TEST` kosong |
| Unit | `pytest tests/unit` | Analisis tautan, APK, QRIS, token bagikan, penyamaran data |
| Integrasi DB | `DATABASE_URL_TEST=... pytest tests/integrasi` | Butuh PostgreSQL (lihat di bawah) |
| Keamanan | `pytest tests/keamanan` | SSRF, unggahan gambar, pembaca QR, asal request, login Admin |
| Pipeline ML | `pytest tests/ml` | Pencegahan kebocoran data, test mutasi pipeline |
| Evaluasi model | `python -m ml.evaluate --konfigurasi ml/data/konfigurasi.json` | Opsi `--versi`, `--min-f1`; menambah penghitung evaluasi test set ([ml/README.md](ml/README.md)) |
| Azure Function | `pytest tests/functions` | Memakai container Cosmos palsu, tanpa SDK Azure |
| Uji beban | `python tests/beban/uji_beban.py --target <url> --keluaran <berkas.json>` | Butuh `httpx`; tidak diawali `test_`, jadi tidak jalan di `pytest`. Panduan: [tests/beban/README.md](tests/beban/README.md) |

Semuanya dalam satu perintah di container Python 3.12:

```bash
docker run --rm -v "$PWD":/src -w /src python:3.12-slim sh -c 'pip install -q -e ".[dev]" && ruff check . && ruff format --check . && pytest'
```

Test di `tests/integrasi/` butuh PostgreSQL:

```bash
docker run -d --rm --name pg-uji -p 127.0.0.1:5433:5432 -e POSTGRES_USER=cekdulu_test -e POSTGRES_PASSWORD=cekdulu_test -e POSTGRES_DB=cekdulu_test postgres:17
DATABASE_URL_TEST=postgresql+psycopg://cekdulu_test:cekdulu_test@127.0.0.1:5433/cekdulu_test pytest tests/integrasi
docker stop pg-uji
```

Hasil terakhir (4 Des 2026): 2.546 lulus, 5 skip, 7 xfail disengaja (batas pembaca QR yang dicatat terbuka di `tests/unit/test_gambar_qr.py`). CI (`.github/workflows/ci.yml`) menjalankan lint, format, dan `pytest --cov=app` dengan PostgreSQL 17, lalu build image, dan push ke GHCR pada push ke `main`. CI gagal bila coverage `app/` di bawah 90% (saat ini 93%). Belum ada: evaluasi model dengan ambang F1 di CI. Ringkasan lengkap: [docs/pengujian.md](docs/pengujian.md).

## 8. Deploy dan update versi

Panduan dari nol, verifikasi, dan masalah umum ada di [docs/panduan-deploy.md](docs/panduan-deploy.md). Skrip `infra/` dijalankan berurutan (perintah yang membuat resource dijalankan setelah daftar resource dan biayanya disetujui):

```text
infra/rencana.sh       cetak rencana resource, tanpa az
infra/10_jaringan.sh   VNet, subnet, NSG (tanpa membuat RG)
infra/20_vm.sh         IP publik statis + DNS, NIC, VM (cloud-init)
infra/30_deploy.sh     deploy lewat Azure Run Command, tunggu /healthz
infra/35_admin.sh      buat akun Admin lewat Run Command
infra/40_statistik.sh  Storage + Cosmos DB + Function (Fase 7)
```

Alat bantu: `infra/15_ssh.sh buka|tutup` (debug sementara), `infra/90_hentikan.sh` (deallocate VM), `infra/00_budget.sh` (opsional). **Update versi** = merge ke `main` (CI membangun dan mendorong image ke GHCR `ghcr.io/jakiek/cekdulu`), lalu jalankan `infra/30_deploy.sh`. Semua resource berprefiks `reguler-kelompok-27-CD` dan bertag `proyek=cekdulu` di resource group bersama; skrip tidak membuat atau menghapus RG. Rincian: [infra/README.md](infra/README.md).

## 9. Struktur repo

```text
app/          FastAPI: routes/, services/ (klasifikasi, analisis tautan, APK, QR, QRIS, putusan, bagikan, statistik),
              models/, templates/, static/, migrasi/ (Alembic), tugas/ (perintah admin dan migrasi)
ml/           dataset (skrip unduh, lisensi), train.py, evaluate.py, model/versi/<versi>/ (joblib + metrics.json),
              notebooks/ (EDA dan perbandingan model)
functions/    Azure Function Fase 7: event_ingest, agregasi_harian, statistik_baca
infra/        skrip Azure CLI (jaringan, VM, deploy, statistik) dan cloud-init
deploy/       compose produksi dan Caddyfile
docker/       entrypoint container
tests/        unit/, integrasi/, keamanan/, ml/, functions/, beban/ (uji beban dan hasilnya)
docs/         GitHub Pages: fitur, arsitektur, ERD, model, pengujian, panduan demo dan deploy;
              rancangan/ dan riset/ (sumber angka)
```

## 10. Keamanan dan privasi

- **Pelindung SSRF:** semua request keluar ke URL pengguna lewat satu modul (`app/services/jaringan_aman.py`): IP privat, loopback, dan metadata cloud ditolak, juga saat redirect dan DNS rebinding; klien mengabaikan proxy dari lingkungan. Perubahan di jalur ini wajib disertai test SSRF.
- **APK hanya header:** endpoint pemeriksaan hanya membaca header di ujung rantai redirect. APK sungguhan tidak pernah diunduh, disimpan, atau disajikan.
- **Unggahan gambar QR:** validasi Pillow (PNG/JPEG/WEBP), batas piksel dan rasio sisi, batas ukuran body di Caddy dan ASGI, tanpa berkas sementara; dekode OpenCV di proses pekerja dengan tenggat dan batas memori.
- **Penyamaran data pribadi:** nomor telepon dan sejenisnya disamarkan sebelum laporan atau hasil bersama disimpan.
- **Token Bagikan:** hanya hash token yang disimpan di DB; tautan kedaluwarsa dalam 7 hari.
- **Login Admin:** kata sandi di-hash argon2id, cookie sesi ditandatangani HMAC, perlindungan CSRF dan pemeriksaan Origin.
- **Jaringan:** DB dan uvicorn tidak dipublikasikan ke host; port 22 tertutup; rate limit membaca IP klien asli lewat Caddy.
- **Rahasia** hanya di `.env` lokal, GitHub Secrets, atau pengaturan aplikasi Azure. Repo memuat `.env.example` saja.
- **Data latih:** contoh tambahan ditulis ulang dari pola berita resmi, bukan chat pribadi. Lisensi dataset dicatat di [ml/data/LISENSI.md](ml/data/LISENSI.md).

## 11. Status dan rencana

Berdasarkan [rancangan §11](docs/rancangan/CekDulu_Senpro.md) dan [GitHub Project](https://github.com/users/Jakiek/projects/1) per 5 Des 2026:

| Fase | Status |
|---|---|
| 0 Persiapan | Selesai; budget alert sengaja tidak dibuat (biaya langganan lab diawasi asprak) |
| 1 Data dan model | Selesai |
| 2 Analisis tautan | Selesai |
| 3 Aplikasi web inti | Selesai |
| 4 Docker dan deploy Azure | Selesai untuk 1 VM, dengan HTTPS dan port 22 tertutup (VM dikelola lewat Run Command) |
| 5 Cek gambar QR | Selesai; belum diuji dengan foto QR nyata dari HP |
| 6 Laporan, Admin, umpan balik | Selesai |
| 7 Function, Cosmos DB, Statistik | Selesai, DoD terbukti di Azure |
| 8 Pengujian dan ketahanan | Sebagian: test otomatis, load test ke VM, dan laporan per kualitas ISO/IEC 25010 ([docs/pengujian.md](docs/pengujian.md)) selesai; screenshot tiap langkah demo sudah diambil; uji dari perangkat HP sungguhan belum |
| 9 Dokumentasi | Selesai: README, Pages, panduan demo dan deploy; catatan penggunaan AI sengaja dilewati |
| 10 Persiapan responsi | Sebagian: skrip demo, tautan demo APK, dan slide siap; video cadangan dan latihan berjalan. Responsi 8 Des 2026 lewat Zoom |
| 11 Setelah responsi | Hapus resource Azure yang tidak dipakai |

Belum dilakukan: uji foto QR nyata, uji pengguna, evaluasi model di CI, uji dua VM sungguhan, pratinjau WhatsApp, dan pengukuran kapasitas maksimum VM. Model dievaluasi pada dataset 2018 dan set modus baru buatan sendiri, bukan pesan WhatsApp nyata.

## 12. Tautan

- Aplikasi: <https://reguler-kelompok-27-cd.japanwest.cloudapp.azure.com/>
- Dokumentasi (Pages): <https://jakiek.github.io/CekDulu/>
- [Panduan deploy](docs/panduan-deploy.md) dan [panduan demo](docs/panduan-demo.md)
- [Slide responsi (PDF)](docs/slide-responsi.pdf) dan [video demo](https://jakiek.github.io/CekDulu/video/demo-cekdulu.mp4) (101 detik, disusun dari tangkapan layar aplikasi di Azure)
- [Rancangan teknis](docs/rancangan/CekDulu_Senpro.md), [arsitektur](docs/arsitektur.md), [model AI](docs/model.md), [pengujian](docs/pengujian.md)
- Lisensi: MIT, lihat [LICENSE](LICENSE).
