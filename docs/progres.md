---
layout: default
title: Progres dan hasil verifikasi
---

# Progres dan hasil verifikasi

Per 8 Desember 2026. Daftar tugas lengkap ada di [GitHub Project "CekDulu Team Backlog"](https://github.com/users/Jakiek/projects/1) (satu issue per tugas rancangan §11). Halaman ini mencatat hasil verifikasi yang tidak tercakup oleh test otomatis, keputusan desain beserta tanggalnya, dan risiko yang masih ada. [Kembali ke beranda](index.md)

## Posisi fase

| Fase | Status |
|---|---|
| 0 Persiapan | Selesai |
| 1 Data dan model | Selesai |
| 2 Analisis tautan | Selesai |
| 3 Aplikasi web inti | Selesai |
| 4 Docker dan deploy Azure | Selesai (1 VM) |
| 5 Cek gambar QR | Selesai; belum diuji dengan foto QR nyata dari HP |
| 6 Laporan, Admin, umpan balik | Selesai |
| 7 Function, Cosmos DB, Statistik | Selesai |
| 8 Pengujian | Sebagian; lihat [pengujian](pengujian.md) |
| 9 Dokumentasi | Selesai |
| 10 Persiapan responsi | Sebagian; responsi Selasa 8 Desember 2026 lewat Zoom |

## Hasil verifikasi di Azure

Aplikasi: <https://reguler-kelompok-27-cd.japanwest.cloudapp.azure.com/> (VM `Standard_B2ls_v2`, japanwest, IP 20.78.149.106 sejak 8 Des).

| Tanggal | Yang diperiksa | Hasil |
|---|---|---|
| 4 Des | `/healthz` lewat HTTPS | `{"status":"ok"}` |
| 4 Des | HTTP ke HTTPS | 308 Permanent Redirect; sertifikat Let's Encrypt sah |
| 4 Des | Port PostgreSQL (5432) dan uvicorn (8000) dari Internet | Timeout (tertutup) |
| 4 Des | VM di-reboot | Aplikasi hidup lagi dalam 31 detik, isi tabel utuh |
| 4 Des | Container ke metadata Azure | 169.254.169.254 dan WireServer diblokir (`DOCKER-USER`); hanya DNS (port 53) ke 168.63.129.16 |
| 4 Des | Cek teks dan cek gambar QR | Berjalan |
| 4 Des | Statistik (Fase 7) | Cek pesan pukul 09.10 UTC muncul di `/statistik` pukul 09.20 UTC (total 1 → 2) |
| 4 Des | Smoke test Azure Function | Tanpa kunci 401, event sah 201, field asing 400, baca 200 |
| 4 Des | Deploy lewat Azure Run Command | Berhasil tanpa SSH (±50 detik); port 22 timeout dari luar |
| 4 Des | Parameter terlindung Run Command (uji canary) | Nilainya tidak muncul di API, Activity Log, maupun berkas agen di VM ([riset](riset/run-command.md)) |
| 5 Des | CPU dan memori saat beban (±286–330 req/s) | Puncak app 54% satu inti, Caddy 22%, PostgreSQL 7%; memori VM maks 981 MB dari 3.905 MB |
| 5 Des | Pesan undangan dengan tautan demo APK | Bahaya, model 98%; redirect 302 lalu header APK terdeteksi lewat jaringan |
| 7 Des | Resource group lab `Resource_Group_25-27` | Dibersihkan total sekitar 15.20–15.32 WIB oleh akun lain di luar proyek: VM, disk, NSG, IP publik, Cosmos DB, dan storage CekDulu ikut terhapus, bersama resource kelompok lain. Data di database lama hilang |
| 8 Des | Deploy ulang dari skrip `infra/` | `10_jaringan` → `20_vm` → `40_statistik` → `30_deploy`, tanpa SSH. IP publik baru 20.78.149.106, nama DNS tetap |
| 8 Des | Verifikasi setelah deploy ulang | `/healthz` 200; HTTP → HTTPS 308; sertifikat Let's Encrypt baru; port 22, 5432, 8000 timeout dari luar; model aktif `20261203-4fc3f148`; pesan undangan → Bahaya 98%, APK terdeteksi lewat jaringan |

## Bug yang ditemukan di luar test otomatis

Ditemukan saat aplikasi dicoba di browser, lalu diperbaiki dan diberi test regresi:

- Penyedia model menerima fungsi pembuat sesi alih-alih sesi, sehingga versi model aktif tidak pernah terbaca dari DB.
- Login Admin ditolak 403 karena `Referrer-Policy: no-referrer` membuat browser mengirim `Origin: null`. Halaman Admin kini memakai `same-origin`.

Ditemukan saat deploy:

- Aturan yang memblokir 168.63.129.16 dari container ikut memblokir DNS Azure, sehingga build gagal. Kini hanya port 53 ke alamat itu yang diizinkan.
- azure-cli 2.93 menolak `--tags` di `az vm create`; tag dipasang dengan `az tag update`.
- `az vm run-command show --instance-view` di azure-cli 2.93 tidak mengembalikan status run command terkelola, jadi status dibaca lewat API REST (`$expand=instanceView`).
- Satu test pekerja QR tidak stabil di CI (`ProcessLookupError` saat proses anak lenyap di tengah pembacaan); diperbaiki 4 Des.

## Keputusan desain

| Tanggal | Keputusan | Alasan |
|---|---|---|
| 2 Des | Test set dikunci dari dataset asli saja; contoh tambahan hanya untuk latih | Metrik tidak boleh terkontaminasi contoh buatan |
| 3 Des | Deploy 1 VM; multi-VM + load balancer jadi rencana pengembangan | Langganan lab hanya mengizinkan 1 VM |
| 3 Des | Budget alert tidak dibuat | Biaya langganan lab diawasi asprak |
| 3 Des | Pesan yang menyebut file `.apk` minimal Bahaya | Dataset 2018 belum mengenal modus APK |
| 3 Des | Model kedua (`20261203-4fc3f148`) dipakai | F1 test 2018 turun 0,013, tetapi recall penipuan modus baru naik dari 0,356 ke 0,956 |
| 4 Des | Statistik memakai Cosmos DB serverless + Functions Flex Consumption | Bayar per pemakaian; slot free tier Cosmos hanya satu per langganan ([riset](riset/azure-fase7.md)) |
| 4 Des | VM dikelola lewat Azure Run Command; port 22 tertutup | Akses mengikuti akun Azure, bukan IP |
| 5 Des | Route demo APK, hanya aktif bila `DEMO_MODE=1` | Analisis tautan bisa didemokan tanpa APK sungguhan |
| 5 Des | Footer kanal pelaporan (IASC OJK, OJK 157) | [Riset kanal pelaporan](riset/kanal-pelaporan.md) |
| 5 Des | Recall modus baru model pertama tidak ditampilkan di halaman Admin | Mengisinya butuh evaluasi ulang set uji terpisah; angkanya (0,356, 16 dari 45) tercatat di [model](model.md) |

## Risiko dan batas yang diterima

- Pekerja pembaca QR bukan sandbox (uid sama dengan proses induk). Satu gambar jebakan menahan satu pekerja sampai 5 detik, jadi beberapa IP bisa membuat fitur QR menjawab 503.
- Konstanta pekerja QR (jumlah pekerja, antrean, batas memori, daur ulang) ditetapkan saat implementasi dan belum diukur di VM.
- OpenCV tidak membaca QR yang mencampur segmen alfanumerik dan byte non-ASCII (QRIS asli berisi ASCII).
- Kapasitas `POST /cek` belum terukur karena uji beban dari satu IP langsung terkena rate limit.
- Nominal rupiah di bawah 8 digit dan nomor yang dipecah baris baru tidak disamarkan di laporan; Admin meninjau sebelum menyetujui.
- Model membaca pola kata, bukan konteks; 7 dari 25 pesan sah di set modus baru keliru dianggap penipuan.
