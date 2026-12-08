---
layout: default
title: CekDulu
---

# CekDulu

CekDulu adalah aplikasi web untuk memeriksa pesan (SMS/WA), tautan, dan gambar QR yang mencurigakan sebelum pengguna membalas, mengklik, memindai, atau mentransfer uang.

Halaman ini adalah dokumentasi progres Senior Project (Senpro).

| | |
|---|---|
| Produk | CekDulu |
| Mata kuliah | Senior Project TI, DTETI UGM |
| Pengembang | Naufal Dzaky, 24/543697/TK/60431 (pengerjaan individu; akun GitHub `Jakiek`) |
| Kode | <https://github.com/Jakiek/CekDulu> (lisensi MIT) |
| Aplikasi di Azure | <https://reguler-kelompok-27-cd.japanwest.cloudapp.azure.com> (aktif sejak 4 Desember 2026; lihat [Panduan deploy](panduan-deploy.md)) |
| Tanggal dokumen | 4 Desember 2026 |

## Isi dokumentasi

| Halaman | Isi |
|---|---|
| [Fitur](fitur.md) | Kebutuhan fungsional, halaman aplikasi, alur pengguna, use case |
| [Arsitektur](arsitektur.md) | Stack, struktur repo, topologi deploy 1 VM, tabel subnetting, rencana multi-VM, komponen jaringan di dalam produk |
| [ERD](erd.md) | Skema PostgreSQL sesuai kode (`app/models/tabel.py`) |
| [Model AI](model.md) | Dataset dan lisensi, algoritma, metrik, keterbatasan, siklus umpan balik |
| [Pengujian](pengujian.md) | Jenis test, hasil terakhir, CI, dan yang belum diuji |
| [Uji pengguna](uji-pengguna.md) | Protokol uji kegunaan 3–5 peserta, tugas, SUS, etika; hasil belum ada |
| [Progres](progres.md) | Hasil verifikasi di Azure, bug di luar test otomatis, keputusan desain, risiko |
| [Slide responsi (PDF)](slide-responsi.pdf) | 20 slide: latar belakang, tujuan, peran, arsitektur, AI, jaringan, cloud, pengujian, tautan (8 Des 2026) |
| [Video demo (MP4, 101 detik)](video/demo-cekdulu.mp4) | Alur fitur dari tangkapan layar aplikasi di Azure (5 Des 2026); bukan rekaman layar langsung |
| [Panduan demo](panduan-demo.md) | Langkah menjalankan lokal dan skenario demo |
| [Panduan deploy](panduan-deploy.md) | Deploy Azure 1 VM dari nol (skenario utama) dan cadangan Vercel |

Wireframe: arah tampilan dan susunan halaman ditulis di `docs/desain-ui.md` di repo (belum ada gambar wireframe terpisah). Ringkasannya ada di [Fitur](fitur.md#halaman-aplikasi).

## Latar belakang dan masalah

Penipuan keuangan lewat pesan dan tautan adalah masalah yang tercatat resmi (rancangan §1; tautan sumber ada di berkas rancangan):

- Indonesia Anti-Scam Centre (IASC) OJK menerima **411.055 laporan** penipuan keuangan dengan kerugian **Rp9 triliun** sejak 22 November 2024 sampai 23 Desember 2025 (Bisnis, Januari 2026).
- OJK mencatat sekitar **1.000 laporan per hari** (Bisnis, Oktober 2025).
- Dana yang berhasil diblokir jauh lebih kecil dari kerugiannya: Rp386,5 miliar diblokir dari kerugian Rp7,8 triliun (Bisnis, November 2025). Jadi pencegahan **sebelum transfer** lebih efektif daripada pemulihan.
- Modus yang dijawab produk ini: pesan hadiah palsu, **APK berkedok undangan/kurir/tagihan**, dan **QR/QRIS palsu**.
  [placeholder: data resmi jumlah kasus modus APK dan QRIS palsu dari OJK/IASC/Komdigi/BI]

Sumber: `docs/rancangan/CekDulu_Senpro.md` §1.

## Pengguna sasaran

- **Utama:** mahasiswa dan keluarganya. Orang tua sering menjadi sasaran, dan anak sering menjadi tempat bertanya. Fitur Bagikan dirancang untuk alur ini.
- **Sekunder:** Admin yang memoderasi laporan.

Uji pengguna belum dijalankan; protokolnya ada di [Uji pengguna](uji-pengguna.md). Gambaran pengguna ini berasal dari rancangan, bukan dari wawancara atau survei.

## Pesaing

| Pesaing | Kelebihan | Celah yang diisi CekDulu |
|---|---|---|
| cekrekening.id (Komdigi) | Basis data rekening yang dilaporkan, resmi | Hanya nomor rekening; tidak menganalisis isi pesan, tautan, atau QR |
| Whoscall (Gogolook) | Identifikasi penelepon, pemindaian SMS | Aplikasi mobile yang harus diinstal; tidak menjelaskan alasan pesan dianggap penipuan |
| VirusTotal / Google Safe Browsing | Reputasi URL global | Berbahasa Inggris dan teknis; tidak memahami pesan berbahasa Indonesia; tidak membaca QRIS |
| Kredibel | Cek nomor telepon atau rekening dari laporan | Tidak menganalisis teks, tautan, atau QR |

[placeholder: fitur dan status tiap pesaing belum diverifikasi ulang; tabel ini dari rancangan §1]

**Pembeda:** web tanpa instalasi, memahami pesan bahasa Indonesia, menggabungkan analisis teks, tautan, dan QR, menjelaskan alasannya dengan bahasa awam, dan hasilnya mudah diteruskan ke keluarga.

## Solusi dan fitur

Cara kerjanya: model klasifikasi teks yang dilatih sendiri menilai pesan (normal, penipuan, atau promo); setiap tautan diperiksa di level jaringan (DNS, rantai redirect, TLS, umur domain, unduhan APK); gambar QR dibaca di server; hasilnya dibagikan lewat tautan singkat.

Status fitur per 3 Desember 2026 (rincian di [Fitur](fitur.md)):

| # | Fitur | Status |
|---|---|---|
| W1 | Cek pesan (label, keyakinan, kata pemicu, saran) | Selesai |
| W2 | Cek tautan (DNS, redirect, TLS, umur domain, deteksi APK) | Selesai |
| W3 | Putusan gabungan dengan penjelasan | Selesai |
| W4 | Lapor pesan dan moderasi Admin | Selesai |
| W5 | Deploy di Azure (1 VM) | Selesai: berjalan dan terverifikasi (HTTPS, port DB tertutup, tahan reboot) |
| W6 | GitHub Actions CI | Sebagian: lint, test, dan build image berjalan; evaluasi model dan push image belum |
| P1 | Halaman Tentang Model | Selesai |
| P2 | Dashboard statistik (Azure Function + Cosmos DB) | Belum |
| P3 | Siklus umpan balik dan versi model | Selesai (diuji di test integrasi; belum pernah dilatih ulang dengan laporan sungguhan) |
| P4 | Halaman edukasi modus penipuan | Selesai |
| P5 | Docker dan docker-compose | Sebagian: compose lokal jalan; compose produksi dengan Caddy sedang dikerjakan |
| P6 | Load test dan health check | Sebagian: `/healthz` ada; load test belum |
| P7 | Deteksi judi online pada tautan | Sebagian: modus judi online ada di data latih dan halaman edukasi; aturan khusus tautan belum |
| P8 | Riwayat cek per browser | Selesai |
| P9 | Cek gambar QR (URL, QRIS) | Selesai di kode; belum diuji dengan foto QR nyata dari HP |
| P10 | Bagikan ke keluarga | Selesai |

Sumber: `docs/rancangan/CekDulu_Senpro.md` §2 dan §11, [Progres](progres.md).

## Metodologi: Kanban/Scrumban

Proyek ini memakai Kanban/Scrumban. Alasannya: pengerjaan dilakukan sendiri, kebutuhan berkembang mengikuti hasil eksperimen ML, dan rilis dilakukan secara bertahap.

Praktiknya: pekerjaan dipecah menjadi tugas kecil per fase (daftar di rancangan §11), setiap tugas diverifikasi dengan lint dan test sebelum diterima, dan commit dibuat kecil per tugas di branch kerja. Papan kerjanya [GitHub Project "CekDulu Team Backlog"](https://github.com/users/Jakiek/projects/1) (Todo, In Progress, Done) dengan satu issue per tugas rancangan §11, ditambah tiga tugas tambahan. Issue berlabel fase dan rubrik (jaringan, cloud, ai). Issue yang selesai ditutup dengan komentar bukti berupa commit atau PR; yang tidak dikerjakan ditutup sebagai *not planned* beserta alasannya.

## Jadwal pengerjaan (Gantt)

Tanggal diambil dari riwayat commit di repo, bukan perkiraan. ■ = dikerjakan, □ = rencana. Masa perancangan sebelum repo dibuat [placeholder: tanggal mulai perancangan, diisi pemilik].

| Pekerjaan | 30 Nov | 1 Des | 2 Des | 3 Des | 4 Des | 5 Des | Setelah responsi |
|---|---|---|---|---|---|---|---|
| F0 Persiapan (kerangka, CI, compose) | ■ | ■ | | ■ | | | |
| F1 Data dan model | | ■ | ■ | ■ | ■ | | |
| F2 Analisis tautan dan SSRF | | ■ | | | | | |
| F3 Aplikasi web inti dan Bagikan | | ■ | | ■ | ■ | | |
| F4 Docker dan deploy Azure | | | | ■ | ■ | | |
| F5 Cek gambar QR | | | | ■ | | | □ foto nyata |
| F6 Laporan, Admin, umpan balik | | | | ■ | | | |
| F7 Function, Cosmos DB, Statistik | | | | | ■ | | |
| F8 Pengujian dan ketahanan | | ■ | ■ | ■ | ■ | | □ |
| F9 Dokumentasi (Pages, README) | | | | ■ | ■ | | □ |
| F10 Responsi | | | | | ■ | ■ | |

## Status per fase

Sumber: `docs/rancangan/CekDulu_Senpro.md` §11 dan [Progres](progres.md).

| Fase | Isi | Status |
|---|---|---|
| 0 | Persiapan (kerangka, CI, compose, Pages, budget alert) | Selesai: kerangka, CI, compose, dan Pages; budget alert opsional (diurus asisten praktikum) |
| 1 | Data dan model | Sebagian: dataset, pipeline, model, dan penjelasan selesai; notebook Colab belum |
| 2 | Analisis tautan (SSRF, APK) | Selesai |
| 3 | Aplikasi web inti dan Bagikan | Selesai |
| 4 | Docker dan deploy ke Azure | Selesai (4 Desember 2026) |
| 5 | Cek gambar QR | Sebagian: kode selesai; uji foto nyata belum |
| 6 | Laporan, Admin, siklus umpan balik | Selesai |
| 7 | Function, Cosmos DB, Statistik | Belum |
| 8 | Pengujian dan ketahanan | Sebagian: test otomatis ada; load test dan uji manual dari HP belum |
| 9 | Dokumentasi | Sedang dikerjakan (halaman ini) |
| 10 | Persiapan responsi | Belum |
| 11 | Setelah responsi | Belum |

## Keterbatasan yang perlu dibaca

- Azure belum di-deploy. Topologi yang akan dipakai ada di [Arsitektur](arsitektur.md).
- Uji pengguna belum dijalankan (protokol sudah ada), dan foto QR nyata dari HP belum diuji.
- Model keliru menganggap sebagian pesan sah sebagai penipuan (lihat [Model AI](model.md)).
- "Tidak terdeteksi APK" tidak sama dengan aman: server penipu bisa menyamarkan header atau memberi respons berbeda untuk bot.
- Hasil CekDulu adalah bantuan, bukan kepastian.
