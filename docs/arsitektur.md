---
layout: default
title: Arsitektur
---

# Arsitektur

Sumber: `docs/rancangan/CekDulu_Senpro.md` §3, §5, §6 (versi terbaru, topologi diubah 3 Desember 2026), `pyproject.toml`, `docker-compose.yml`, `Dockerfile`, `docker/entrypoint.sh`, dan kode di `app/`. [Kembali ke beranda](index.md).

**Status deploy:** Azure **sedang dikerjakan**; belum ada resource yang menyala. [placeholder: URL aplikasi di Azure] [placeholder: status final deploy, diisi pemilik]

## Stack

| Lapisan | Pilihan | Catatan |
|---|---|---|
| Bahasa | Python 3.12 (`requires-python >=3.12,<3.13`) | Satu bahasa dari model sampai API |
| Web | FastAPI, Jinja2, HTMX (`app/static/js/htmx.min.js`), CSS sendiri | Tanpa SPA atau build JavaScript |
| Server | uvicorn | Di belakang Caddy pada deploy |
| ML | scikit-learn (TF-IDF + LinearSVC terkalibrasi), joblib | Lihat [Model AI](model.md) |
| Analisis tautan | `httpx` (redirect manual), `dnspython`, `ssl`/`socket`, `tldextract`, RDAP | Semua request keluar lewat pelindung SSRF |
| Baca QR | `opencv-python-headless` (`QRCodeDetector`), Pillow | Proses pekerja terpisah dengan tenggat dan batas memori |
| Database | PostgreSQL 17, SQLAlchemy (async, `psycopg`), Alembic | Container di VM yang sama |
| Admin | `argon2-cffi`, cookie bertanda tangan HMAC, CSRF | Login Admin |
| Container | Docker, docker-compose | Image `python:3.12-slim`, pengguna non-root |
| CI | GitHub Actions | Lihat [Pengujian](pengujian.md) |
| Reverse proxy | Caddy | Pada deploy 1 VM; konfigurasinya sedang dikerjakan |
| Event dan statistik | Azure Function + Cosmos DB | **Belum** (Fase 7) |

## Struktur repo

```
CekDulu/
├── app/
│   ├── routes/      halaman, admin, admin_model, admin_moderasi, bersama, edukasi, laporan, riwayat
│   ├── services/    analisis_tautan, rantai, apk, jaringan_aman (SSRF), info_jaringan, fitur_url,
│   │                gambar_qr, pekerja_qr, qris, putusan, bersama, laporan, privasi, versi_model
│   ├── models/      tabel.py (model SQLAlchemy)
│   ├── migrasi/     Alembic, migrasi 0001 sampai 0004
│   ├── ml/          praproses dan pemuatan model
│   ├── tugas/       buat_admin, daftarkan_model, isi_edukasi, bersihkan
│   ├── templates/   Jinja2
│   └── static/      css, js, ikon.svg
├── ml/              train.py, evaluate.py, uji_terpisah.py, ekspor_laporan.py,
│                    data/ (konfigurasi, pembagian, LISENSI), model/versi/<versi>/
├── tests/           unit, integrasi, keamanan, ml
├── docker/          entrypoint.sh
├── docs/            halaman ini, rancangan, riset
├── Dockerfile, docker-compose.yml, .github/workflows/ci.yml
└── (sedang dikerjakan) infra/, deploy/
```

Folder `functions/` (Azure Function) yang ada di rancangan belum dibuat.

## Topologi deploy: 1 VM

Perubahan 3 Desember 2026 (disetujui pemilik): langganan lab hanya mengizinkan 1 VM, dan resource provider Azure Database for PostgreSQL belum terdaftar. Karena itu semua komponen berjalan di satu VM. [placeholder: konfirmasi asisten praktikum soal batas 1 VM]

```
Internet
   |  HTTP/HTTPS ke IP publik VM (statis)
   v
VNet cekdulu-vnet 10.20.0.0/16
 └── snet-app 10.20.1.0/24 ── NSG nsg-app
      └── vm-cekdulu (Ubuntu LTS, Docker Compose)
           ├── caddy   :80/:443  reverse proxy, batas body, X-Forwarded-For ditimpa
           ├── app     :8000     FastAPI + model (hanya di jaringan Docker internal)
           └── db      :5432     PostgreSQL 17 (hanya di jaringan Docker internal, volume persisten)
```

Aturan:

- Port yang terbuka ke Internet hanya 80/443 (Caddy). PostgreSQL dan uvicorn tidak dipublikasikan ke host, sehingga tidak bisa dijangkau dari luar VM.
- Port 22 tertutup secara bawaan. VM dikelola lewat Azure Run Command (deploy `infra/30_deploy.sh`, akun Admin `infra/35_admin.sh`), yang aksesnya mengikuti akun Azure, bukan IP. Untuk debug, `infra/15_ssh.sh buka` membuka 22 sementara hanya untuk IP pemanggil/32 (kunci SSH, tanpa password).
- uvicorn berjalan dengan `--proxy-headers --forwarded-allow-ips=<IP Caddy di jaringan Docker>`, supaya rate limit membaca IP klien yang asli.
- Semua status (hasil bersama, sesi Admin, versi model aktif) ada di PostgreSQL, bukan di memori aplikasi, sehingga data bertahan saat container di-restart.

**NSG `nsg-app`:**

| Prioritas | Arah | Port | Sumber | Aksi |
|---|---|---|---|---|
| (ditetapkan di skrip `infra/`) | Masuk | 80, 443 | Internet | Izinkan |
| (ditetapkan di skrip `infra/`) | Masuk | 22 | IP pemanggil/32, hanya sementara lewat `infra/15_ssh.sh buka` (bawaan: tidak ada) | Izinkan |
| 65500 (bawaan) | Masuk | Semua | Semua | Tolak (DenyAllInbound) |

Nomor prioritas aturan khusus belum ditulis di sini karena skrip `infra/` sedang dikerjakan.

Catatan biaya: budget alert dipasang **sebelum** resource lain (belum dipasang per 3 Desember 2026). VM di-*deallocate* saat tidak dipakai; disk dan IP publik statis tetap ditagih. [placeholder: ukuran VM dan region yang diizinkan langganan lab; harga dari Azure Pricing Calculator]

## Tabel subnetting

Dihitung untuk subnet di atas. Azure mencadangkan **5 alamat** di setiap subnet: alamat jaringan (.0), gateway bawaan (.1), dua alamat untuk pemetaan DNS Azure (.2 dan .3), dan alamat broadcast (alamat terakhir). Rincian lima alamat ini dari dokumentasi umum Azure; rancangan hanya menyebut "5 alamat" dan belum ada catatan riset di `docs/riset/`.

| Jaringan | CIDR | Alamat jaringan | Broadcast | Rentang host | Jumlah host | Bisa dipakai VM (setelah 5 cadangan Azure) |
|---|---|---|---|---|---|---|
| VNet `cekdulu-vnet` | 10.20.0.0/16 | 10.20.0.0 | 10.20.255.255 | 10.20.0.1 – 10.20.255.254 | 65.534 | (dibagi ke subnet) |
| **snet-app** (deploy) | 10.20.1.0/24 | 10.20.1.0 | 10.20.1.255 | 10.20.1.1 – 10.20.1.254 | 254 | 251 (10.20.1.4 – 10.20.1.254) |
| snet-data (rencana) | 10.20.2.0/24 | 10.20.2.0 | 10.20.2.255 | 10.20.2.1 – 10.20.2.254 | 254 | 251 (10.20.2.4 – 10.20.2.254) |
| snet-mgmt (rencana) | 10.20.3.0/24 | 10.20.3.0 | 10.20.3.255 | 10.20.3.1 – 10.20.3.254 | 254 | 251 (10.20.3.4 – 10.20.3.254) |

Perhitungan: /24 menyisakan 8 bit host, jadi 2^8 = 256 alamat dan 256 − 2 = 254 host. /16 menyisakan 16 bit host: 2^16 = 65.536 alamat dan 65.534 host. Setelah 5 alamat dicadangkan Azure, 256 − 5 = 251 alamat bisa diberikan ke VM. Pada rencana multi-VM, `snet-web` memakai blok 10.20.1.0/24 yang sama dengan `snet-app`.

## Rencana pengembangan: multi-VM

**Belum di-deploy.** Disajikan sebagai diagram saat presentasi.

```
Internet --> [Load Balancer Standard, probe /healthz]
VNet cekdulu-vnet 10.20.0.0/16
├── snet-web  10.20.1.0/24 --> vm-web-1, vm-web-2 (Caddy + FastAPI + model)
├── snet-data 10.20.2.0/24 --> vm-data (PostgreSQL), tanpa IP publik
├── snet-mgmt 10.20.3.0/24 --> vm-jump, satu-satunya pintu SSH
└── (keluar)  Azure Function --> Cosmos DB
```

Kode aplikasi sudah disiapkan untuk multi-VM:

- semua status ada di PostgreSQL;
- migrasi, pendaftaran model, dan aktivasi versi memakai *advisory lock*;
- versi model aktif diikuti setiap VM dalam 15 detik.

Jadi pindah ke multi-VM hanya mengubah infrastruktur. Hal ini **belum pernah diuji** dengan dua VM sungguhan. Rincian NSG per subnet untuk rencana ini belum ditulis ulang di rancangan; yang baru ada hanyalah diagram di atas.

## Komponen jaringan di dalam produk

Sumber: rancangan §5 dan §6, kode di `app/services/`.

### Analisis tautan

Untuk setiap URL dari pesan atau hasil baca QR:

| Pemeriksaan | Cara | Sinyal risiko |
|---|---|---|
| Struktur URL | parsing (`fitur_url.py`) | IP mentah di host, punycode, subdomain sangat banyak, pemendek URL, kata "login/verifikasi/hadiah", path `.apk` |
| DNS | `dnspython` | Domain tidak resolve |
| Rantai redirect | `httpx`, redirect **manual**, maks 5 lompatan (`MAKS_LOMPATAN = 5`), timeout 5 detik | Banyak lompatan, berakhir di domain berbeda |
| TLS | handshake `ssl` | Tanpa HTTPS, sertifikat tidak cocok atau sangat baru |
| Umur domain | RDAP | Domain berumur kurang dari 30 hari. [placeholder: ketersediaan RDAP untuk domain .id (PANDI)] |
| Unduhan APK | header respons di ujung rantai | Ujung rantai adalah file aplikasi Android |

### Pelindung SSRF

Fitur ini membuat server mengakses URL dari pengguna, sehingga rawan SSRF. Aturannya (rancangan §5, `app/services/jaringan_aman.py`):

- DNS di-resolve dulu, lalu IP dicek. Ditolak: IP privat, loopback, link-local, multicast, dan IP yang tidak global, termasuk **169.254.169.254** (metadata VM Azure).
- **168.63.129.16** (IP platform Azure: WireServer, DNS virtual, probe LB) diblokir eksplisit karena secara teknis "global" tetapi hanya terjangkau dari dalam VM Azure. Sumber: `docs/riset/azure-ip-platform.md` (Microsoft Learn, diakses 1 Des 2026).
- Dipasang di tingkat transport `httpx` (`TransportAman`): resolve, cek IP, lalu *IP pinning* (koneksi ke IP yang sudah dicek, dengan header Host dan SNI tetap ke nama asli). Port hanya 80 dan 443, `trust_env=False`.
- Redirect diikuti manual dan pengecekan diulang di setiap lompatan, termasuk request untuk deteksi APK. Semua request keluar memakai `buat_klien()`.
- Test khusus ada di `tests/keamanan/test_ssrf.py` (lihat [Pengujian](pengujian.md)).

### Deteksi APK

Modus undangan, paket kurir, dan tagihan mengirim tautan yang ujungnya mengunduh file `.apk`. Cara mendeteksinya tanpa mengunduh file:

1. Ikuti rantai redirect dengan pelindung SSRF di setiap lompatan.
2. Di lompatan terakhir kirim `HEAD`. Jika server menolak, kirim `GET` mode *stream* dan tutup koneksi setelah header diterima, tanpa membaca isi.
3. Tandai APK jika `Content-Type: application/vnd.android.package-archive`, atau `Content-Disposition` memuat nama file `.apk`/`.xapk`, atau path akhir berakhiran `.apk`/`.xapk`.
4. Jika APK terdeteksi, putusan langsung **Bahaya** apa pun hasil model teks.
5. Aturan pendamping: pesan yang menyebut file `.apk` membuat putusan minimal Bahaya, walaupun tautannya mati atau tidak ada.

**Keterbatasan:** server penipu bisa menyamarkan `Content-Type` atau memberi respons berbeda untuk bot dan untuk HP (*cloaking*). "Tidak terdeteksi APK" tidak sama dengan aman. Isi file APK tidak dianalisis.

### Cek gambar QR

Alur: unggah gambar, validasi, baca QR dengan OpenCV, lalu arahkan isinya.

| Isi QR | Tindakan |
|---|---|
| URL | Masuk analisis tautan (termasuk deteksi APK) |
| QRIS (diawali `000201`) | Uraikan TLV: tampilkan nama merchant (tag 59) dan kota (tag 60), periksa CRC (tag 63, CRC-16/CCITT-FALSE). Tidak menilai keaslian merchant |
| Teks biasa | Masuk model teks |
| Tidak terbaca | Pesan "QR tidak terbaca" |

Sumber spesifikasi: EMVCo MPM v1.1 lewat `docs/riset/qris.md`. Rincian khusus QRIS Indonesia masih bersumber sekunder.

Keamanan unggahan (sumber: rancangan §6 dan [Progres](progres.md)): hanya PNG/JPEG/WebP (dicek dengan Pillow, bukan ekstensi); batas body 2 MiB ditambah 16 KiB kelonggaran multipart; batas piksel 25 MP dan rasio sisi maks 5; dekode di proses pekerja dengan tenggat 5 detik, batas memori, dan antrean (penuh dijawab 503); gambar diproses di memori dan **tidak disimpan**. Beberapa konstanta (jumlah pekerja, antrean, batas memori) belum diukur di VM kecil.

## Data dan privasi

- Nomor telepon, rekening, dan email disamarkan sebelum disimpan.
- Pesan hasil cek biasa tidak disimpan teksnya; hanya label, skor, fitur, dan ringkasan aman.
- Gambar QR tidak disimpan.
- Hasil bersama berisi ringkasan saja, menyimpan hash token, dan kedaluwarsa dalam 7 hari (dihapus oleh `python -m app.tugas.bersihkan`).
- Laporan komunitas hanya disimpan jika pengguna mencentang persetujuan.
