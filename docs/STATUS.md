# Status CekDulu

Diperbarui di akhir setiap tugas. Checklist tugas ada di §11 `docs/rancangan/CekDulu_Senpro.md`. File ini mencatat posisi kerja, keputusan, resource Azure yang menyala, dan hal yang menunggu pemilik.

## Posisi terbaru (5 Des 2026)

- **Responsi Selasa 8 Desember 2026, demo lewat share screen Zoom.** Target semua selesai Minggu malam 6 Des.
- Selesai dan di-commit hari ini (belum di-push): route demo APK (`/demo/undangan` → `/demo/undangan.apk`, hanya header, aktif bila `DEMO_MODE=1`; ditinjau, 79 test), footer kanal pelaporan (IASC, OJK 157), keputusan pemilik di rancangan (footer, demo APK, UNIQUE §8), LICENSE atas nama pemilik, placeholder GPG cloud-init dihapus, CPU/memori VM saat beban (`tests/beban/hasil-vm-20261205-cpu.json`: puncak app 54% satu inti, memori VM maks 981 MB). Suite lengkap: 2.627 lulus, 5 skip, 7 xfail, coverage 93%.
- Screenshot cadangan tiap langkah demo (62 gambar) di `presentasi/screenshot/` (lokal). Deck, prompter, dan panduan demo PDF disesuaikan untuk Zoom dan 8 Des.
- **Di-deploy 5 Des 2026 dari branch `543697` (commit `e727cdf`) dengan `DEMO_MODE=1`** (`REPO_BRANCH=543697` di `infra/parameter.env` lokal). Terverifikasi di Azure: `/demo/undangan` 302 → `/demo/undangan.apk` 200, header APK, isi 0 byte; pesan B → Bahaya, model 98%, APK terdeteksi lewat jaringan (hairpin VM ke IP publiknya sendiri berjalan); footer tampil. PR #6 di-merge 5 Des (`a9189d7`), CI `main` hijau (uji, build, publikasi GHCR); VM di-deploy ulang dari `main` dengan `DEMO_MODE=1` dan dicek: route demo 302, `/statistik` 200, port 22 timeout. Sesudah responsi: `DEMO_MODE=0` lalu deploy ulang.
- **GitHub Project dibuat 5 Des 2026:** https://github.com/users/Jakiek/projects/1, 53 issue dari §11 + 3 tambahan. 47 ditutup (45 selesai dengan bukti commit/PR, 2 *not planned*: budget alert dan catatan penggunaan AI), 2 In Progress (uji UI dari HP sungguhan, latihan pertanyaan), 4 Todo (foto QR nyata, video cadangan, responsi, penutupan Azure).
- Keputusan 5 Des: recall model lama di `/admin/model` tetap "-" (disebut lisan, 0,356).

## Posisi 4 Des 2026, malam

- **Jadwal responsi dipindah** (info dosen, 4 Des 2026): ke minggu depan, bersamaan dengan pekan ujian. [placeholder: tanggal pasti responsi]. Ada waktu ±1 minggu.
- **Keputusan pemilik (4 Des 2026):** VM dikelola lewat Azure Run Command, port 22 ditutup secara bawaan; `infra/15_ssh.sh buka|tutup` untuk debug sementara (rancangan §3). Centsible dicek sebagai pembanding: mereka membuka 22 ke IP sendiri lewat portal dan update manual via SSH, jadi tidak ada pola yang ditiru.

- PR #5 (Fase 7) sudah di-merge ke `main`. CI `main` sesudahnya gagal karena test flaky `test_anak_yang_sibuk_ikut_mati_saat_induk_mati_mendadak` (`ProcessLookupError` saat anak lenyap di antara `open` dan `read` `/proc/<pid>/stat`), sehingga image GHCR Fase 7 belum terbit. Diperbaiki di `543697` (`0a331ea`), **belum di-push**.
- **Fase 7 sudah di-deploy ke VM** (`infra/30_deploy.sh` dari `main`, `STATISTIK_*` terpasang). `/statistik` di Azure menjawab 200. DoD Fase 7 terbukti: cek pesan pukul 09.10 UTC muncul di dashboard pukul 09.20 UTC (total 1 → 2).
- **Run Command jalan di Azure (4 Des malam):** `infra/30_deploy.sh` deploy dalam ±50 detik tanpa SSH, run command terhapus sesudahnya; `allow-ssh-pemilik` dihapus dan port 22 terbukti tertutup dari luar. Uji canary: nilai `protectedParameters` tidak muncul di API, Activity Log, maupun berkas agen di VM (`docs/riset/run-command.md`). Bug yang ketemu saat uji sungguhan: `az vm run-command show --instance-view` di azure-cli 2.93 mengembalikan `instanceView` kosong, jadi polling memakai `az rest` GET `$expand=instanceView`. Belum: `infra/35_admin.sh` belum dicoba (password diketik pemilik).
- README ditulis ulang setara Centsible, laporan pengujian ISO/IEC 25010 di `docs/pengujian.md`, catatan-belajar Fase 7. Deck/prompter/panduan demo PDF belum diperbarui untuk Fase 7 dan Run Command.
- Langkah berikutnya: push `0a331ea` (pemilik), GitHub Project (menunggu `gh auth refresh -s project`), laporan pengujian ISO/IEC 25010, README, deck Fase 7. Urutan lengkap: `handoff/HANDOFF_2026-12-04.md` (lokal).

## Posisi saat ini (30 Nov 2026, sesi pertama setelah handoff)

- **Fase 6 selesai (3 Des 2026)**; berikutnya Fase 7 (Function, Cosmos DB, Statistik) yang butuh Azure, atau Fase 8 (pengujian). **Riwayat model (3 Des 2026):** kode Fase 1–3 selesai dan ditinjau. **Model kedua** (`20261203-4fc3f148`, LinearSVC) dilatih dengan 200 contoh modus baru tambahan (`ml/data/contoh_tambahan.csv`, hanya latih).
  - Test set terkunci (228 pesan, dataset 2018): akurasi 0,939, F1 macro 0,922, recall penipuan 62/67. Model pertama (`20261202-f389b07b`): 0,947, 0,935, 62/67. Selisihnya dari promo yang ditebak penipuan (3 → 5) dan normal yang ditebak promo (2 → 3).
  - Set uji modus baru terpisah (70 pesan, `ml/data/uji_modus_baru.csv`): recall penipuan 0,956 (43/45), akurasi 0,871. Model pertama di set yang sama: recall 0,356, akurasi 0,457. Kelemahannya: 7 dari 25 pesan sah (5 normal, 2 promo; antara lain undangan, lowongan, kurir, QRIS, tagihan) ditebak penipuan. Near-duplikat ke data latih 0%.
  - Jejak evaluasi: test set utama sudah dievaluasi 3 kali, set modus baru 2 kali (satu untuk model lama sebagai pembanding).
  - **Model kedua dipakai (keputusan pemilik 3 Des 2026).** Ini pengecualian sadar atas aturan "aktifkan hanya jika tidak lebih buruk" (rancangan §4, P3). F1 test 2018 turun 0,013, tetapi penipuan yang tertangkap tetap 62/67, dan recall penipuan modus baru naik dari 0,356 ke 0,956.
- **Fase 5 (cek gambar QR), 3 Des 2026: kode selesai dan ditinjau dua kali (tinjauan kode).**
  - Bagian-bagiannya:
    - `/cek-qr` dengan tab Gambar QR;
    - validasi Pillow (PNG/JPEG/WEBP, 25 MP, rasio sisi maks 5);
    - batas body 2 MiB + 16 KiB di ASGI;
    - dekode OpenCV di proses pekerja (tenggat 5 detik, `RLIMIT_AS`, daur ulang 50 permintaan, antrean 4, lalu 503);
    - parser QRIS (`app/services/qris.py`);
    - tabel `hasil_qr`.
  - QR atau QRIS yang memuat tautan selalu lewat analisis tautan, jadi tautan APK menghasilkan Bahaya.
  - Sudah dicek di browser dengan gambar QR buatan generator.
  - Belum: uji 10–20 **foto QR nyata dari HP** (butuh pemilik; DoD "foto dari HP").
  - Berikutnya: Fase 6 (laporan/Admin).
- **Riwayat fase:** Fase 0, Persiapan.
- **Selesai di lokal (branch `543697`, belum di-push):**
  - repo git `main` + branch kerja `543697` (NIU disimpulkan dari nama berkas laporan pemilik; ganti nama branch jika salah);
  - kerangka FastAPI (`/` Halo, `/healthz`), pytest (2 test), ruff, `.github/workflows/ci.yml`, Dockerfile awal (non-root), docker-compose (app + postgres:17, port hanya di 127.0.0.1), README awal, LICENSE MIT, `docs/index.md` untuk Pages;
  - verifikasi: ruff bersih, pytest 2 lulus (coverage 100%), `docker compose up` menampilkan "Halo" dan `/healthz` ok.
- **Python 3.12 di Mac:** lewat container `python:3.12-slim` (perintah di README). Belum ada virtualenv 3.12 lokal; opsi berikutnya `brew install uv` lalu `uv venv --python 3.12` jika pemilik mau.
- **Prioritas pemilik:** Junior Project (SiagaPanas, repo terpisah) dikerjakan lebih dulu. CekDulu berjalan sesuai arahan pemilik.

## Persiapan responsi (4 Des 2026)

- **Panduan deploy** `docs/panduan-deploy.md` (juga di Pages): skenario A Azure 1 VM dari nol (langkah 0–9, verifikasi, masalah umum) dan skenario B cadangan Vercel + Neon. Perintah inisialisasi DB skenario B sudah dicoba ke DB lokal (migrasi, 6 artikel, 2 versi model).
- **Riset Vercel** `docs/riset/vercel.md`: bundle Python 500 MB, lifespan didukung, body 4,5 MB, Hobby 300 dtk / 2 GB, region `iad1`. `multiprocessing` tidak disebut di dokumentasi, jadi cek gambar QR di Vercel belum pasti jalan. Jalur Vercel belum pernah dicoba.
- **Sidik jari GPG Docker** dihitung sendiri dari `https://download.docker.com/linux/ubuntu/gpg` (SHA-256 berkas `1500c1f5…a570`): kunci primer `9DC8 5822 9FC7 DD38 854A E2D8 8D81 803C 0EBF CD88`, sama dengan nilai di `infra/cloud-init.yaml`. Placeholder di cloud-init menunggu persetujuan pemilik untuk dihapus.
- **PPT responsi** dua varian di `presentasi/` (tidak di-commit): `CekDulu_Responsi_A_Azure.pptx` dan `CekDulu_Responsi_B_Vercel.pptx`, memakai template UGM dari PPT Junpro. Slide 11 varian A menampilkan daftar verifikasi tanpa centang sampai langkah 8 panduan deploy benar-benar dijalankan; setelah itu deck dibuat ulang dengan centang.
- Pages `index.md` kini mencantumkan nama dan NIM pemilik (dari PPT Junpro pemilik).

## Fase 6 (Laporan, Admin, siklus umpan balik): selesai 3 Des 2026

DoD "demo dua versi model di halaman Admin" sudah dicek di browser lokal. Langkahnya:
- `20261202` diaktifkan, lalu halaman Tentang Model dan `pemeriksaan.versi_model_id` ikut berganti dalam <20 detik tanpa restart.
- Mengaktifkan `20261203` tanpa centang "lebih buruk" ditolak (400). Dengan centang berhasil dan tercatat di log.
- Versi aktif dikembalikan ke `20261203-4fc3f148` sesuai keputusan pemilik.

**Isi fase:**
- Login Admin: argon2id, cookie HMAC, CSRF + Origin. Halaman `/admin*` memakai `Referrer-Policy: same-origin`, karena `no-referrer` membuat browser mengirim `Origin: null` sehingga login mustahil.
- Riwayat (P8) dan Edukasi (P4).
- Laporan dengan persetujuan dan penyamaran:
  - `privasi.py` menangkap ≥8 digit Unicode dengan pemisah 1–3 karakter, telepon rumah, dan penanda `[nomor HP]`;
  - `ke_teks_model` memetakan penanda ke token model;
  - persetujuan tanpa duplikat (kunci advisory per teks; label bentrok ditolak).
- Versi model:
  - artefak per versi di `ml/model/versi/<versi>/`;
  - registri `daftarkan_model` (aman dua VM);
  - penyedia model membaca baris `aktif` dengan TTL 15 detik;
  - `/admin/model` dengan perbandingan dan konfirmasi;
  - kunci advisory di migrasi Alembic.
- Siklus P3: `ml.ekspor_laporan` menyamarkan ulang semua baris dari DB. Sumber laporan dan `contoh_tambahan.csv` ditandai `hanya_latih`, sehingga tidak pernah masuk test set. `--tandai-laporan` hanya menandai id yang hash-nya ada di `hash_latih` versi itu.

**Bug yang ditemukan lewat uji browser (lolos test, sudah diperbaiki dan diberi test regresi):**
- Penyedia model menerima fungsi `pabrik_sesi` alih-alih sesi, sehingga versi aktif tidak pernah terbaca dari DB.
- Login Admin 403 karena `Origin: null`.

**Tinjauan:** tinjauan kode 2 putaran, putusan akhir terima. Test: lihat commit terakhir (ruff + pytest hijau).

**Tindak lanjut kecil:**
- Nominal Rp <8 digit tidak disamarkan.
- Nomor yang dipecah baris baru tidak tersamarkan (disengaja; Admin meninjau).
- `ekspor` memakai `id IN (...)`, bisa mendekati batas parameter jika CSV puluhan ribu baris.
- Laporan yang tak terpakai tetap `dipakai_di_versi IS NULL`.
- `jumlah_evaluasi_test`: `pembagian.json` = 3, `metrics.json` 20261203 = 2 (evaluasi ulang setelah latih). Jangan salah kutip.

**Menunggu keputusan pemilik:**
- **Recall modus baru `20261202` tampil "-" di `/admin/model`.** Angka 0,356 hanya tercatat di dokumen, tidak di berkas yang bisa dibaca mesin (`uji_terpisah.json` hanya menyimpan sha dan jumlah evaluasi). Untuk mengisinya, model lama harus dievaluasi ulang pada set modus baru, dan itu menambah hitungan evaluasi set tersebut (2 → 3). Pilihannya: evaluasi ulang lalu simpan hasil per versi (misalnya `ml/data/uji_terpisah_hasil.json`, dan `Dockerfile` perlu menyalinnya), atau biarkan "-" lalu sebutkan angkanya secara lisan saat demo.
- **Privasi artefak model berbasis laporan.** Kosakata TF-IDF dan `hash_latih` membawa teks pengguna, padahal model di-commit ke repo publik (Dockerfile menyalin `ml/model/`). Putuskan sebelum versi pertama berbasis laporan di-commit: saring kosakata, atau jangan commit model itu.
- **§8 rancangan:** cantumkan UNIQUE `versi_model.nama` (migrasi 0004) dan `artikel_edukasi.modus` (migrasi 0003).
- **Kanal pelaporan:** isi placeholder §9 disclaimer dan §13 dari `docs/riset/kanal-pelaporan.md`. Usulan footer: "CekDulu hanya alat bantu, bukan kepastian. Kalau sudah telanjur jadi korban, segera hubungi bank kamu dan lapor lewat iasc.ojk.go.id atau OJK 157."

**Wajib sebelum deploy (Fase 4):**
- uvicorn `--proxy-headers --forwarded-allow-ips`; tanpa itu rate limit laporan dan login Admin berlaku untuk semua pengguna sekaligus.
- `LINGKUNGAN=produksi` dan `KUNCI_SESI_ADMIN` sama di kedua VM.

## Langkah berikutnya

1. Repo publik https://github.com/Jakiek/CekDulu dibuat ulang 3 Des 2026 dengan riwayat bersih, dan `main` serta `543697` sudah di-push oleh pemilik (push selalu dijalankan pemilik). **CI pertama hijau** (run 47037186214 di repo baru: job `uji` dan `build` lulus). Peringatan: `actions/checkout@v4` dan `setup-python@v5` masih memakai Node.js 20 yang sudah usang, jadi naikkan versinya di tugas CI berikutnya.
2. Aktifkan GitHub Pages (`main` `/docs`) dan GitHub Project (Team Backlog); jadikan tugas §11 sebagai issue.
3. Deploy Azure 1 VM: skrip di `infra/` dan `deploy/` siap dan ditinjau lewat tinjauan kode (perbaikan masuk). **Apply menunggu konfirmasi pemilik** (3 Des 2026). Budget alert opsional.
   - Urutan: isi `infra/parameter.env` (IP pemilik, path kunci SSH) dan `.env.produksi`, lalu `rencana.sh` → `10_jaringan.sh` → `20_vm.sh` → `30_deploy.sh`.
   - Prasyarat `30_deploy.sh`: branch yang dipakai sudah di-push (default `main`; berkas `deploy/` baru ada di `543697`).
   - `Standard_B2ls_v2` tersedia di japanwest tanpa batasan (`az vm list-skus`, 3 Des 2026).
   - Belum diuji di VM sungguhan: cloud-init, aturan `DOCKER-USER` (blokir 169.254.169.254 dan 168.63.129.16), HTTPS Let's Encrypt untuk `*.japanwest.cloudapp.azure.com`.
   - `[placeholder]` sidik jari GPG Docker di cloud-init: dokumentasi Docker tidak mencantumkannya. Cocokkan dengan `gpg --show-keys` pada kunci resmi sebelum deploy pertama; jika salah, cloud-init berhenti dengan galat (gagal aman).
4. Fase 1 dimulai dengan riset dataset (`peneliti`: lisensi dan jumlah per kelas).

## Menunggu pemilik

- **`az login` ulang.** Token Azure CLI kedaluwarsa (tidak aktif >12 jam). Langganan yang terbaca: `DTETI-LabIT` (langganan departemen).
- Konfirmasi NIU `543697` untuk nama branch.
- PR `543697` → `main` (menunggu persetujuan pemilik). Pages dari `/docs` juga akan menerbitkan `docs/STATUS.md` dan `docs/rancangan/`; putuskan apakah itu boleh publik.
- Langganan Azure untuk pengembangan: `DTETI-LabIT` atau Azure for Students pribadi, beserta region dan resource group yang boleh dipakai.
- Konfirmasi departemen soal layanan Azure yang tersedia dan deploy akhir di akun departemen.
- Nama pemegang hak cipta di `LICENSE` (sementara `Jakiek`).

## UI: toggle tema (4 Des 2026)

- Tombol bulan/matahari di header utama dan Admin (`app/static/js/tema.js`, dimuat sinkron di `<head>`, CSP tetap 'self'). Bawaan terang, pilihan disimpan di `localStorage`; tema gelap tidak lagi otomatis ikut `prefers-color-scheme` (keputusan pemilik).
- Tema gelap baru biru-batu (token di `docs/desain-ui.md`), semua pasangan teks ≥4,5:1. Polesan: seleksi teks, kursor, scrollbar, hover/tekan tombol, reduced-motion.
- Dicek di browser: terang, gelap, hasil Bahaya, lebar 320px tanpa luapan, tema bertahan antarhalaman. Test 2.193 lulus (termasuk integrasi DB).
- Sudah di-deploy ke VM Azure dari `main` (PR #4) dan dicek di URL Azure: tombol tema jalan, latar gelap `#0F1520`.

## Resource Azure aktif

Dibuat 4 Des 2026 di `Resource_Group_25-27` (japanwest), semuanya bertag `proyek=cekdulu`, `pemilik=543697`:

| Resource | Nama | Catatan |
|---|---|---|
| VM | `reguler-kelompok-27-CD` | `Standard_B2ls_v2`, Ubuntu 24.04, **menyala** (ditagih per jam) |
| Disk OS | `reguler-kelompok-27-CD-osdisk` | 30 GB StandardSSD_LRS |
| IP publik | `reguler-kelompok-27-CD-ip` | statis 20.78.174.194, `reguler-kelompok-27-cd.japanwest.cloudapp.azure.com` |
| NIC, VNet, NSG | `-nic`, `-vnet` (10.20.0.0/16, `snet-app` 10.20.1.0/24), `-nsg` | 80/443 terbuka. **SSH 22 tertutup** sejak 4 Des malam (`15_ssh.sh tutup`, dicek dari luar: timeout); VM dikelola lewat Run Command |
| Storage | `regulerkelompok27cdfunc` | untuk Function App |
| Cosmos DB serverless | `reguler-kelompok-27-cd-cosmos` | db `cekdulu`, container `events` (TTL 90 hari) dan `statistik`, pk `/tanggal` |
| Function App Flex Consumption | `reguler-kelompok-27-cd-func` (+ plan Flex bertag) | `/api/event`, `/api/statistik`, timer agregasi tiap 10 menit; biaya per pemakaian (≈USD 0,6/bln) |

Aplikasi: https://reguler-kelompok-27-cd.japanwest.cloudapp.azure.com/ (branch `main`). Verifikasi langkah 8 lulus: healthz, 308, sertifikat Let's Encrypt, 5432/8000 tertutup, reboot (hidup lagi 31 detik, data utuh), cek teks dan cek QR jalan. Akun Admin belum dibuat (password diketik pemilik). Setelah responsi: `infra/90_hentikan.sh` (deallocate) atau `infra/99_hapus_semua.sh`.

Kendala saat deploy, sudah diatasi:
- azure-cli 2.93 menolak `--tags` di `az vm create`. VM dibuat tanpa `--tags`, lalu diberi tag dengan `az tag update`; `infra/20_vm.sh` disesuaikan.
- Aturan DOCKER-USER yang memblokir 168.63.129.16 ikut memblokir DNS Azure, sehingga build Docker gagal. Di VM dan di `infra/cloud-init.yaml`, port 53 ke alamat itu kini diizinkan; WireServer HTTP dan 169.254.169.254 tetap diblokir.

## Keputusan yang sudah diambil

- **3 Des 2026, keputusan pemilik (Azure):**
  - Deploy diturunkan ke **1 VM** karena langganan lab hanya mengizinkan 1 VM. Multi-VM + LB menjadi rencana pengembangan (rancangan §3).
  - Langganan `DTETI-LabIT`, RG bersama `Resource_Group_25-27` (japanwest), peran "Praktikan" (tidak boleh membuat/menghapus RG), VM `Standard_B2ls_v2`, prefiks `reguler-kelompok-27-CD`, tag `proyek=cekdulu`.
  - **Budget alert opsional**, karena pengawasan biaya diurus asprak. Keputusan ini menggantikan aturan "budget alert sebelum resource pertama".
  - Apply ke Azure ditunda sampai pemilik konfirmasi.
- **1 Des 2026, arahan pemilik:** fokus ke kode aplikasi secara keseluruhan; **Azure ditunda** (budget alert dan resource menunggu arahan berikutnya). Centsible (`Senpro/Senior-Project_Centsible`, catatan di `catatan-pribadi/centsible_analysis.md`) dipakai sebagai pembanding: tiru lapisan service yang rapi, harness evaluasi model dengan hasil per versi, coverage gate, dan DB test yang ikut berjalan di CI; hindari lingkup berlebihan, issue ditutup tanpa bukti, dan klaim dataset/uji coba yang tidak dijalankan.
- **Urutan kerja kode:** Fase 2 (analisis tautan, SSRF, APK) didahulukan karena tidak butuh data, berjalan paralel dengan riset dataset; lalu lapisan DB, Fase 1 (model), Fase 3 (halaman + Bagikan), Fase 5 (QR), Fase 6.
- **Catatan untuk route/infra Fase 3–4 (dari tinjauan kode):**
  - `/h/<token>`: jangan catat path mentah di access log uvicorn/Caddy (filter `uri`); header `Referrer-Policy: no-referrer`, `Cache-Control: no-store`, dan `X-Robots-Tag: noindex`;
  - rate limit untuk tombol Bagikan dan untuk `/h/<token>`;
  - `pemeriksaan_id` harus milik sesi pemanggil (cookie P8);
  - putuskan apakah crawler pratinjau WA ikut menaikkan `jumlah_dibuka`;
  - `alembic upgrade` di entrypoint bisa berebut saat dua VM web menyala bersamaan (Fase 4);
  - NTP di VM;
  - Dockerfile belum menyalin `ml/model/`, jadi tanpa itu aplikasi diam-diam berjalan tanpa model teks; salin model ke image atau setel `MODEL_PATH`/`METRICS_PATH`;
  - HSTS di Caddy setelah HTTPS aktif;
  - `COOKIE_SECURE=1` di belakang Caddy;
  - uvicorn `--proxy-headers --forwarded-allow-ips=<IP Caddy>` dan Caddy menimpa `X-Forwarded-For`; tanpa ini, semua klien berbagi satu kuota rate limit.
- **Tindak lanjut pipeline model (dari tinjauan kode, kecil):**
  - test snapshot keluaran `praproses` yang terikat `VERSI_PRAPROSES` (perubahan `fitur_url`/tldextract bisa mengubah hash);
  - `evaluate.py` jangan menulis `pembagian.json` secara default, dan izinkan evaluasi model lama pada `versi_kunci` baru jika irisan latih-uji kosong (dibutuhkan untuk perbandingan versi P3);
  - prosedur `--cabut-uji` untuk contoh uji yang harus dicabut;
  - catat di README bahwa `--tanpa-test` tidak mencatat contoh baru sebagai latih;
  - URL berupa IP telanjang tanpa skema belum diekstrak.
- **Utang teknis (selesai 1 Des 2026):** helper privat lintas modul diganti fungsi publik `fitur_url.cari_url` dan `privasi.saring_data_pribadi`. Keluaran `praproses` dikunci test snapshot (36 probe), dan `VERSI_PRAPROSES` tetap 1.
- **Aturan `.apk` (disetujui pemilik 3 Des 2026, ditulis di §5 langkah 5):** pesan yang menyebut file `.apk` membuat putusan **minimal Bahaya** (sebelumnya hanya +0,2). Pemicunya: uji dengan model sungguhan memperlihatkan pesan kurir APK dinilai aman karena dataset 2018 belum mengenal modus ini.
- **Desain UI arah A "tenang dan hangat" (disetujui pemilik 3 Des 2026):** acuan di `docs/desain-ui.md` (latar krem, biru tua, judul serif sistem, ikon sprite sendiri, hasil berurutan: putusan → tindakan → alasan → detail teknis terlipat). Semua halaman sudah dirombak; kontras WCAG AA diuji otomatis di `tests/test_tampilan.py`. Tindak lanjut kecil: huruf Plus Jakarta Sans (butuh izin unduh), kalimat "Model menilai pesan ini: pesan biasa" di samping putusan Bahaya bisa membingungkan, dan karakter ikon lama di `NAMA_TINGKAT`/`IKON_TINGKAT` tidak terpakai.
- **Kata pemicu (3 Des 2026):** "Kata yang memicu" hanya ditampilkan jika model menebak penipuan. Jika tingkat naik karena aturan (APK/tautan) sementara model menebak normal/promo, kata itu menjelaskan tebakan model, bukan bahayanya, jadi tidak ditampilkan.
- **Keputusan Fase 5 (3 Des 2026).**
  - `/cek-qr` punya kuota rate limit sendiri dengan nilai yang sama seperti `/cek`.
  - Kartu QRIS netral (tidak dinilai). Gaya waspada dipakai hanya jika CRC salah atau payload rusak.
  - Isi yang hanya berupa tautan (tanpa kata) tidak dinilai model teks, baik di `/cek` maupun `/cek-qr`, sesuai tabel §6.
  - Foto dikecilkan di browser (sisi 2000 px, JPEG 0,9) sebelum diunggah.
- **Spesifikasi QRIS** diverifikasi dari teks EMVCo MPM v1.1 (salinan pihak ketiga, SHA-256 dicatat) di `docs/riset/qris.md`: tag 59/60/63, CRC, dan panjang dalam karakter. Placeholder §6 rancangan sudah diisi atas persetujuan pemilik (3 Des 2026).
- **Catatan untuk Fase 4 / hardening (dari tinjauan kode):**
  - Caddy `request_body max_size` harus `BATAS_BODY_BYTE` (2.113.536 byte), bukan 2 MB;
  - satu gambar jebakan menahan satu pekerja 5 detik, sehingga beberapa IP bisa membuat fitur QR 503 (risiko sisa yang diterima);
  - pekerja bukan sandbox (uid sama dengan induk);
  - `starlette._utils.get_route_path` adalah API privat, dijaga oleh test;
  - konstanta berikut ditetapkan eksekutor dan perlu diukur di B1s: `KELONGGARAN_MULTIPART_BYTE`, `MAKS_DEKODE_BERSAMAAN`, `MAKS_ANTREAN`, `TENGGAT_ANTRE_DETIK`, `BATAS_MEMORI_TAMBAHAN_BYTE`, `DAUR_ULANG_PERMINTAAN`, `SISI_MAKS_ASLI`;
  - OpenCV 5.1 tidak membaca QR yang mencampur segmen alfanumerik dan byte non-ASCII (xfail; QRIS asli ASCII).
- **Halaman Tentang Model (3 Des 2026)** menampilkan hasil set modus baru: per modus, "x dari y pesan sah keliru dianggap penipuan" (dihitung dari confusion matrix), dan catatan keterbatasan. Tanggal dan nama algoritma sudah ramah (`app/format_id.py`).
- **Contoh modus baru dan set uji terpisah (3 Des 2026).**
  - Sumber pola dari situs resmi (BI, OJK, Polri, Komdigi/InfoPublik, bank) ada di `docs/riset/dataset.md` §4 (S1–S27). Sumber paling lemah: judi online lewat SMS (hanya media) dan ciri pesan investasi.
  - Judi online dan investasi bodong diberi label `penipuan`.
  - Contoh latih dan set uji ditulis dua penulis terpisah. Ada 6 baris uji yang terlalu mirip dengan contoh latih (difflib ≥0,72); semuanya ditulis ulang sebelum evaluasi pertama.
  - Pipeline: `ml/uji_terpisah.py` (isolasi, cek tumpang tindih, jejak `ml/data/uji_terpisah.json` dengan riwayat sha), sudah ditinjau lewat tinjauan kode.
  - Tindak lanjut kecil:
    - `ValueError` dari `hitung_near_duplikat` pada vocabulary kosong belum ditangkap;
    - pesan sah tentang undangan/lowongan masih sering ditebak penipuan, jadi perlu pembanding sah tambahan (latih) di putaran berikutnya.
- **Test set dikunci 2 Des 2026** dari dataset asli saja (keputusan pemilik). Contoh tambahan ditulis menyusul, hanya untuk latih; modus baru diukur dengan set uji terpisah yang dilaporkan terpisah.
- **Kolom `pemeriksaan.ringkasan` (disetujui pemilik 3 Des 2026, ditulis di §8):** kolom `pemeriksaan.ringkasan` JSONB berisi ringkasan aman (tingkat, judul, alasan generik, saran, domain tersamar, ada_apk; tanpa teks pesan). Kolom ini dibutuhkan tombol Bagikan dan Riwayat P8, karena teks pesan tidak disimpan. Sudah dikerjakan lewat migrasi `0002`.
- **Kontrak layanan:** fungsi tulis di `app/services/bersama.py` meng-commit sesi yang diberikan. Judul tingkat putusan hanya bersumber dari `putusan.JUDUL`. Kosakata tingkat: aman/waspada/bahaya (analisis tautan memakai `aman_sementara` secara internal).
- **Desain pelindung SSRF:** dipasang di tingkat transport httpx (`TransportAman`), dengan resolve → cek IP → IP pinning (Host header + SNI ke nama asli), port hanya 80/443, `trust_env=False`, dan redirect diikuti manual. Semua request keluar memakai `buat_klien()`.

- **Senpro = CekDulu**, pemeriksa pesan, tautan, dan QR penipuan. Temanya keamanan digital, berbeda dari Junpro (iklim), sesuai syarat orisinalitas.
- **Rancangan v2** hanya mencakup proyek akhir. Tugas lab kelompok ada di Lampiran A.
- **Tiga tambahan v2** pilihan pemilik:
  - P9: cek gambar QR (OpenCV; URL → analisis tautan, QRIS → nama merchant + cek CRC);
  - deteksi APK di ujung rantai redirect (hanya header, file tidak diunduh);
  - P10: Bagikan ke keluarga (token acak yang di-hash, berlaku 7 hari, disimpan di PostgreSQL karena ada 2 VM di belakang LB).
- **Di luar lingkup:** aplikasi mobile, integrasi WhatsApp, IndoBERT/deep learning, penjelasan via LLM, AKS, login pengguna umum. OCR, bot Telegram, dan analisis isi APK dicatat sebagai pengembangan berikutnya.
- **Stack:** Python 3.12, FastAPI + Jinja2 + HTMX, scikit-learn (TF-IDF + LR/SVM/NB), PostgreSQL di container, Azure VNet 3 subnet + NSG + LB Standard + jump host, Azure Function + Cosmos DB free tier, image di GHCR, GitHub Actions.
- **Pelajaran dari Centsible:**
  - deploy ke Azure sejak Fase 4, bukan di minggu terakhir;
  - issue ditutup hanya dengan bukti;
  - tidak menjanjikan dataset atau uji coba yang tidak dijalankan.

## Placeholder

Daftar lengkap ada di §13 rancangan. Yang sudah terjawab dicatat di sini beserta file di `docs/riset/`:
- Lisensi dan jumlah per kelas dataset: CC BY-SA 4.0, label 0/1/2 = normal/penipuan/promo, 569/335/239. Diverifikasi dari berkas asli (`docs/riset/dataset.md` §6, `ml/data/LISENSI.md`). Dataset diunduh 1 Des 2026 atas izin pemilik ke `ml/data/raw/` (tidak di-commit).
- IP platform Azure 168.63.129.16 (`docs/riset/azure-ip-platform.md`).
- Spesifikasi QRIS: tag 59/60/63, CRC, dan format TLV terverifikasi dari teks EMVCo MPM v1.1 (3 Des 2026); rincian khusus QRIS Indonesia masih sekunder (`docs/riset/qris.md`).
