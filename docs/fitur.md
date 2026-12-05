---
layout: default
title: Fitur
---

# Fitur

Sumber: `docs/rancangan/CekDulu_Senpro.md` §2, §5 sampai §7, §9; `docs/desain-ui.md`; [Progres](progres.md). Status per 3 Desember 2026. [Kembali ke beranda](index.md).

## Kebutuhan fungsional

Penomoran FR dibuat untuk halaman ini dan diturunkan dari butir W1–W6 dan P1–P10 di rancangan §2 (rancangan sendiri belum memberi nomor FR).

| FR | Kebutuhan | Butir rancangan | Status |
|---|---|---|---|
| FR-01 | Pengguna menempel pesan dan mendapat label (normal, penipuan, promo), tingkat keyakinan, kata pemicu, dan saran tindakan | W1 | Selesai |
| FR-02 | Sistem mengekstrak tautan dari pesan, lalu memeriksa DNS, rantai redirect (maks 5 lompatan), TLS, umur domain, dan fitur URL | W2 | Selesai |
| FR-03 | Sistem mendeteksi unduhan APK di ujung rantai redirect dari header respons, tanpa mengunduh file | W2 | Selesai |
| FR-04 | Sistem menolak request keluar ke alamat internal (pelindung SSRF) | W2 (keamanan §5) | Selesai |
| FR-05 | Sistem menggabungkan skor teks dan tautan menjadi putusan Aman, Waspada, atau Bahaya beserta alasan awam. Tautan APK atau pesan yang menyebut `.apk` membuat putusan minimal Bahaya | W3 | Selesai |
| FR-06 | Pengguna mengunggah gambar QR; sistem membaca isinya (URL, QRIS, atau teks) dan mengarahkannya ke analisis yang sesuai | P9 | Selesai di kode; belum diuji foto nyata |
| FR-07 | Untuk QRIS, sistem menampilkan nama merchant dan kota serta memeriksa CRC, tanpa menilai keaslian merchant | P9 | Selesai |
| FR-08 | Pengguna membuat tautan hasil bersama (`/h/<token>`) yang berlaku 7 hari, berisi ringkasan tanpa teks pesan, dengan tombol kirim lewat WA | P10 | Selesai |
| FR-09 | Pengguna melaporkan pesan dengan persetujuan; data pribadi disamarkan sebelum disimpan | W4 | Selesai |
| FR-10 | Admin masuk, memoderasi laporan (setujui dengan label atau tolak) | W4 | Selesai |
| FR-11 | Admin melihat daftar versi model, membandingkannya, dan mengaktifkan satu versi | P3 | Selesai |
| FR-12 | Laporan yang disetujui masuk data latih tambahan untuk melatih versi berikutnya | P3 | Selesai (diuji di test integrasi; belum pernah dipakai melatih dengan laporan sungguhan) |
| FR-13 | Halaman Tentang Model menampilkan metrik, confusion matrix, versi, dan keterbatasan | P1 | Selesai |
| FR-14 | Pengguna melihat dan menghapus riwayat cek pada browser yang sama (tanpa akun) | P8 | Selesai |
| FR-15 | Pengguna membaca halaman edukasi modus penipuan | P4 | Selesai |
| FR-16 | Dashboard statistik (jumlah cek per label, domain yang sering dilaporkan, jumlah tautan APK) | P2 | **Belum** (Fase 7) |
| FR-17 | Deteksi indikasi judi online pada tautan berbasis aturan | P7 | **Belum** (modus judi online baru ada di data latih dan edukasi) |

Kebutuhan non-fungsional yang diterapkan di kode: batas unggahan 2 MiB dan validasi gambar dengan Pillow, gambar tidak disimpan, rate limit, header keamanan, token bagikan disimpan sebagai hash, dan tampilan yang nyaman di HP.

## Halaman aplikasi

Sumber: rancangan §9, `docs/desain-ui.md`, dan daftar route di `app/routes/`.

| Halaman | Alamat | Isi | Status |
|---|---|---|---|
| Beranda / Cek | `/` | Tab Pesan/Tautan (kotak teks) dan tab Gambar QR | Ada |
| Cek pesan | `POST /cek` | Hasil: kartu putusan, tindakan, alasan, kata pemicu, detail teknis tautan (terlipat), tombol Bagikan dan Laporkan | Ada |
| Cek gambar QR | `POST /cek-qr` | Hasil dari isi QR; kartu QRIS jika ada | Ada |
| Hasil bersama | `/h/<token>` | Versi ringkas dan besar untuk dibuka di HP keluarga | Ada |
| Riwayat saya | `/riwayat` | Daftar cek pada sesi browser ini | Ada |
| Edukasi | `/edukasi` | Kartu modus penipuan, termasuk APK dan QRIS palsu | Ada |
| Tentang Model | `/tentang-model` | Metrik, confusion matrix, versi, hasil set modus baru, keterbatasan | Ada |
| Laporan | `/laporan/form`, `POST /laporan` | Formulir lapor dengan persetujuan | Ada |
| Admin: masuk | `/admin/masuk` | Login Admin | Ada |
| Admin: Moderasi | `/admin/moderasi` | Antrean laporan | Ada |
| Admin: Model | `/admin/model` | Daftar versi dan aktivasi | Ada |
| Statistik | (belum ada) | Grafik mingguan, domain, jumlah APK | **Belum** |
| Cek kesehatan | `/healthz` | Untuk health check | Ada |

Wireframe terpisah belum dibuat. Arah visual (latar krem, biru tua, hasil berurutan dari putusan ke tindakan ke alasan ke detail teknis) disetujui pemilik 3 Desember 2026 dan ditulis di `docs/desain-ui.md`.

## Alur pengguna

### Cek pesan, tautan, atau QR

```
Pengguna            CekDulu                         Hasil
   |  tempel pesan     |                              |
   |------------------>| praproses + model teks       |
   |                   | ekstrak tautan               |
   |                   | DNS, redirect, TLS, umur,    |
   |                   |   header APK (via pelindung  |
   |                   |   SSRF di setiap lompatan)   |
   |                   | gabungkan jadi putusan       |
   |<------------------| kartu putusan + tindakan     |
   |                   |   + alasan + detail teknis   |
   |  (atau) unggah QR |                              |
   |------------------>| validasi gambar, baca QR     |
   |                   | URL -> analisis tautan       |
   |                   | QRIS -> merchant + cek CRC   |
   |                   | teks -> model teks           |
```

Teks pesan dari cek biasa tidak disimpan. Yang disimpan hanya label, skor, fitur, dan ringkasan aman.

### Bagikan ke keluarga

1. Di halaman Hasil, pengguna menekan "Bagikan ke keluarga".
2. Server membuat token acak 128 bit (`secrets.token_urlsafe(16)`), menyimpan hash SHA-256-nya dan ringkasan hasil di tabel `hasil_bersama`, lalu mengembalikan tautan `/h/<token>`.
3. Pengguna menekan "Kirim lewat WA" (membuka `wa.me` dengan tautan itu) atau menyalin tautan.
4. Keluarga membuka `/h/<token>`: huruf besar, satu putusan, satu alasan, satu saran. Setelah 7 hari halaman menjawab "Tautan sudah kedaluwarsa" (HTTP 410).

### Laporkan dan moderasi

1. Pengguna menekan "Laporkan", menempel ulang pesan, memilih jenis, dan **wajib** mencentang persetujuan.
2. Sistem menyamarkan tautan, nomor HP, angka panjang, dan email, lalu menyimpan laporan dengan status `menunggu`.
3. Admin membuka `/admin/moderasi`, menyunting teks bila perlu, memilih label akhir, lalu setujui atau tolak.
4. Laporan yang disetujui masuk `data_latih_tambahan` dan dipakai saat pengembang melatih versi berikutnya.

### Ganti versi model

Admin membuka `/admin/model`, membandingkan dua versi pada test set yang sama, lalu mengaktifkan satu versi. Mengaktifkan versi yang lebih buruk butuh centang konfirmasi. Aplikasi mengikuti perubahan itu dalam 15 detik tanpa restart.

## Use case

Aktor: **Pengguna umum** (tanpa akun), **Penerima tautan** (keluarga yang membuka hasil bersama), dan **Admin**.

```
                +--------------------------------------------+
                |                  CekDulu                   |
 Pengguna       |  UC1  Cek pesan / tautan                   |
 umum  -------->|  UC2  Cek gambar QR                        |
                |  UC3  Bagikan hasil ke keluarga            |
                |  UC4  Laporkan pesan (dengan persetujuan)  |
                |  UC5  Lihat / hapus riwayat                |
                |  UC6  Baca edukasi dan Tentang Model       |
                |                                            |
 Penerima ----->|  UC7  Buka hasil bersama                   |
 tautan         |                                            |
                |  UC8  Masuk sebagai Admin                  |
 Admin -------->|  UC9  Moderasi laporan                     |
                |  UC10 Bandingkan dan aktifkan versi model  |
                +--------------------------------------------+
   UC2 memakai UC1 (isi QR berupa tautan atau teks)
   UC3 memperluas UC1 dan UC2 (butuh hasil cek)
   UC9 dan UC10 mensyaratkan UC8
```

| UC | Nama | Prasyarat | Hasil |
|---|---|---|---|
| UC1 | Cek pesan / tautan | Ada teks | Putusan, alasan, saran |
| UC2 | Cek gambar QR | Gambar PNG/JPEG/WebP, maks 2 MiB | Putusan atau kartu QRIS; pesan "QR tidak terbaca" bila gagal |
| UC3 | Bagikan hasil | Ada hasil cek | Tautan `/h/<token>` berlaku 7 hari |
| UC4 | Laporkan pesan | Centang persetujuan | Laporan `menunggu` dengan teks tersamarkan |
| UC5 | Riwayat | Cookie sesi browser | Daftar cek pada browser itu |
| UC7 | Buka hasil bersama | Tautan yang belum kedaluwarsa | Ringkasan tanpa teks pesan |
| UC8 | Masuk Admin | Akun Admin dan `KUNCI_SESI_ADMIN` terisi | Sesi dengan cookie bertanda tangan dan CSRF |
| UC9 | Moderasi | Sudah masuk | Laporan disetujui (masuk data latih) atau ditolak (teks dihapus) |
| UC10 | Versi model | Sudah masuk | Versi aktif berganti |
