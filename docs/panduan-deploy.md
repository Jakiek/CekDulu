---
layout: default
title: Panduan deploy
---

# Panduan deploy CekDulu

Dua jalur deploy, dari yang utama ke cadangan:

- **Skenario A (utama): Azure, 1 VM.** Sesuai rancangan §3 dan batas langganan lab DTETI-LabIT.
- **Skenario B (cadangan): Vercel.** Dipakai hanya jika skenario A tidak selesai sebelum responsi. Lihat bagian [Skenario B](#skenario-b-cadangan-vercel).

[Kembali ke beranda](index.md).

## Batas langganan lab (spesifikasi yang harus dipatuhi)

| Hal | Nilai | Akibatnya bagi skrip |
|---|---|---|
| Langganan | `DTETI-LabIT` | `az account set --subscription DTETI-LabIT` |
| Resource group | `Resource_Group_25-27` (japanwest), **dipakai bersama** kelompok 25 dan 26 | Skrip tidak membuat dan tidak menghapus RG |
| Peran | "Praktikan": boleh membuat resource, tidak boleh membuat/menghapus RG | Semua resource dibuat di RG yang sudah ada |
| Jumlah VM | **maksimal 1** | Topologi 1 VM; multi-VM + load balancer jadi rencana pengembangan |
| Azure Database for PostgreSQL | provider belum terdaftar | PostgreSQL berjalan sebagai container di VM |
| Penamaan | prefiks `reguler-kelompok-27-CD` | `reguler-kelompok-27-CD-vnet`, `-nsg`, `-ip`, `-nic`, `-osdisk` |
| Tag | `proyek=cekdulu`, `pemilik=<NIU>` | Skrip hapus hanya menyentuh resource bertag ini |
| Ukuran VM | `Standard_B2ls_v2` (2 vCPU, 4 GiB RAM) | Sama dengan VM kelompok lain di RG ini |
| Budget alert | opsional, diurus asprak | `infra/00_budget.sh` boleh dilewati |

## Skenario A: Azure 1 VM

### Gambaran hasil akhir

```
Internet
   │ 80/443  (22 tertutup; VM dikelola lewat Azure Run Command)
   ▼
IP publik statis  reguler-kelompok-27-cd.japanwest.cloudapp.azure.com
   ▼
VNet 10.20.0.0/16 ── snet-app 10.20.1.0/24 ── NSG (subnet + NIC)
   ▼
VM Ubuntu 24.04 (Docker Compose)
  ├── caddy  :80/:443   HTTPS Let's Encrypt otomatis, satu-satunya yang membuka port
  ├── app    :8000      FastAPI + model, hanya di jaringan Docker
  └── db     :5432      PostgreSQL 17, jaringan Docker internal (tanpa akses Internet)
```

### Langkah 0. Siapkan laptop (sekali saja, ±5 menit)

1. Pastikan alatnya ada:

   ```bash
   az version && gh --version && git --version
   ```

2. Login Azure dan pilih langganan lab:

   ```bash
   az login
   ```

   ```bash
   az account set --subscription DTETI-LabIT
   ```

3. Cek bahwa RG bersama bisa dibaca (perintah ini hanya membaca):

   ```bash
   az group show -n Resource_Group_25-27 --query "{nama:name, lokasi:location}" -o table
   ```

4. Kunci SSH. Deploy tidak memakai SSH (lihat Langkah 6), tetapi VM tetap dibuat dengan kunci publik, dipakai bila kamu membuka SSH sementara untuk debug. Mac ini sudah punya `~/.ssh/id_rsa.pub` (RSA 2048), yang diterima Azure. Kalau ingin kunci baru:

   ```bash
   ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519
   ```

### Langkah 1. Kirim kode ke GitHub (wajib sebelum deploy)

VM mengambil kode dari GitHub, bukan dari laptop. Berkas `deploy/` dan `infra/` baru ada di branch lokal `543697`, jadi:

1. Push branch kerja:

   ```bash
   git push origin 543697
   ```

2. Buat PR ke `main` lalu merge (atau lewat halaman GitHub):

   ```bash
   gh pr create --base main --head 543697 --title "Fase 4 dan 6: Admin, versi model, infra Azure 1 VM" --body "Fase 6 selesai, skrip deploy Azure 1 VM, dokumentasi Pages."
   ```

   ```bash
   gh pr merge --merge
   ```

3. Aktifkan GitHub Pages: repo → Settings → Pages → Source "Deploy from a branch" → `main` / `/docs` → Save. Halaman terbit di `https://jakiek.github.io/CekDulu/` dalam 1–2 menit.

### Langkah 2. Isi dua berkas konfigurasi (±5 menit)

Keduanya gitignored dan tidak pernah di-commit.

**a. `infra/parameter.env`**

```bash
cp infra/parameter.env.example infra/parameter.env
```

Isi di `infra/parameter.env`:

| Variabel | Isi |
|---|---|
| `LANGGANAN` | `DTETI-LabIT` |
| `PEMILIK` | NIU, misalnya `543697` |
| `KUNCI_SSH_PUBLIK` | `~/.ssh/id_rsa.pub` (atau `~/.ssh/id_ed25519.pub`) |
| `REPO_BRANCH` | `main` (setelah merge di langkah 1) |
| sisanya | biarkan bawaan; kosongkan semua `BUDGET_*` |

Penting: tidak ada IP yang perlu diisi. Port 22 tertutup, dan deploy berjalan lewat Azure Run Command, yang aksesnya mengikuti akun Azure (RBAC langganan). Pemilik dan asprak bisa men-deploy dari jaringan mana pun (Wi-Fi kampus, hotspot HP) tanpa mengubah NSG. Akun yang dipakai perlu izin membuat Run Command di RG (`Microsoft.Compute/virtualMachines/runCommands/write`); kalau ditolak, minta asprak menambahkan.

**b. `.env.produksi`**

```bash
cp .env.produksi.example .env.produksi
```

```bash
openssl rand -hex 24
```

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(48))"
```

| Variabel | Isi |
|---|---|
| `POSTGRES_PASSWORD` | hasil `openssl rand -hex 24` |
| `DOMAIN` | `reguler-kelompok-27-cd.japanwest.cloudapp.azure.com` |
| `BASE_URL_PUBLIK` | `https://reguler-kelompok-27-cd.japanwest.cloudapp.azure.com` |
| `KUNCI_SESI_ADMIN` | hasil perintah `python3 -c ...` di atas |

Untuk demo tautan APK, ubah `DEMO_MODE=0` menjadi `DEMO_MODE=1` di `.env.produksi` lalu jalankan `infra/30_deploy.sh`; kembalikan ke `0` dan deploy ulang sesudah demo (panduan di [Panduan demo](panduan-demo.md)).

### Langkah 3. Lihat rencana dan setujui (tanpa membuat apa pun)

```bash
infra/rencana.sh
```

Perintah ini hanya mencetak daftar resource yang akan dibuat: VNet, subnet, NSG, IP publik statis, NIC, VM, dan disk OS 30 GB. Tidak ada perintah `az` yang dijalankan.

Resource yang mulai ditagih setelah langkah 4: VM `Standard_B2ls_v2`, disk Standard SSD 30 GB, dan IP publik Standard statis. Angka harganya masih `[placeholder: harga dari Azure Pricing Calculator]`; VNet dan NSG sendiri tidak berbayar.

### Langkah 4. Buat jaringan (±1 menit)

```bash
infra/10_jaringan.sh
```

Membuat `reguler-kelompok-27-CD-vnet` (10.20.0.0/16), subnet `snet-app` (10.20.1.0/24), dan NSG dengan dua aturan izin saja: 80 dan 443 dari Internet. Port 22 tidak dibuka. Skrip berhenti jika 10.20.0.0/16 bertabrakan dengan VNet kelompok lain di RG.

**Sudah pernah deploy dengan SSH (versi lama)?** NSG-mu masih punya aturan `allow-ssh-pemilik` (22 dari IP-mu). Jalankan `infra/10_jaringan.sh` (menghapusnya otomatis, lalu memastikan hanya 80/443 yang terbuka) atau cukup `infra/15_ssh.sh tutup`, lalu cek `infra/15_ssh.sh status` dan `nc -vz -w 5 <IP> 22` (harus gagal). Setelah itu pakai `infra/30_deploy.sh` seperti biasa.

Cek di portal: Resource group → filter tag `proyek : cekdulu` → VNet dan NSG muncul.

### Langkah 5. Buat VM (±3 menit, lalu cloud-init ±5–10 menit)

```bash
infra/20_vm.sh
```

Membuat IP publik statis dengan nama DNS, NIC (NSG ikut dipasang), dan VM Ubuntu 24.04 dengan `infra/cloud-init.yaml`. Di boot pertama, cloud-init:

- memasang Docker dari repo resmi (berhenti jika sidik jari kunci GPG tidak cocok);
- membuat swap 2 GB, chrony (jam), dan pembaruan keamanan otomatis;
- memblokir akses container ke metadata Azure (169.254.169.254 dan 168.63.129.16), kecuali port 53 ke 168.63.129.16 (resolver DNS Azure) yang tetap dibuka.

Di akhir, skrip mencetak IP publik dan nama DNS VM.

### Langkah 6. Deploy aplikasi (±10–15 menit; build image di VM)

```bash
infra/30_deploy.sh
```

Skrip ini mengirim satu skrip ke VM lewat **Azure Run Command** (agen VM menjalankannya sebagai root; tanpa SSH, tanpa scp). Di VM, skrip tersebut:

1. menunggu cloud-init selesai;
2. meng-clone repo publik sebagai user `deploy` dan mengecek berkas `deploy/` sudah ada di branch;
3. menulis `.env.produksi` dengan izin 600 dan pemilik `deploy` (tidak lewat git);
4. menjalankan `docker compose up -d --build` (Caddy, app, PostgreSQL).

Lalu laptop menunggu `/healthz` menjawab lewat HTTPS.

Isi `.env.produksi` dikirim sebagai *protected parameter*: tidak muncul di perintah `az` atau riwayat shell. Bahwa Azure tidak menampilkannya kembali dan tidak mencatatnya di Activity Log: (terverifikasi dengan uji canary 4 Des 2026, `docs/riset/run-command.md`). Run command dihapus otomatis setelah selesai. Skrip gagal dengan galat jelas jika skrip di VM keluar dengan kode bukan 0 (bukan sekadar "perintah terkirim"). Tiap panggilan Run Command ±30 detik di luar lama skripnya, dan keluaran yang ditampilkan dibatasi 4 KB terakhir.

Saat container app menyala, entrypoint menjalankan migrasi database, mengisi artikel edukasi, dan mendaftarkan versi model.

### Langkah 7. Buat akun Admin

Username dan password diketik di prompt (password tersembunyi, diminta dua kali, minimal 12 karakter). Password dikirim ke VM sebagai protected parameter, bukan lewat argumen perintah, dan tidak muncul di keluaran (soal log Azure: (terverifikasi dengan uji canary 4 Des 2026, `docs/riset/run-command.md`)):

```bash
infra/35_admin.sh --username admin
```

### Langkah 8. Verifikasi (bukti untuk presentasi)

Jalankan dari laptop. Ambil tangkapan layar setiap hasilnya untuk PPT.

| Cek | Perintah | Hasil yang benar |
|---|---|---|
| Aplikasi hidup | `curl -fsS https://reguler-kelompok-27-cd.japanwest.cloudapp.azure.com/healthz` | `{"status":"ok"}` |
| HTTP dialihkan ke HTTPS | `curl -sI http://reguler-kelompok-27-cd.japanwest.cloudapp.azure.com/ \| head -1` | `308` |
| Sertifikat sah | buka URL di browser | ikon gembok tanpa peringatan |
| SSH tertutup | `nc -vz -w 5 <IP> 22` | gagal/timeout |
| PostgreSQL tertutup | `nc -vz -w 5 <IP> 5432` | gagal/timeout |
| uvicorn tertutup | `nc -vz -w 5 <IP> 8000` | gagal/timeout |
| Data bertahan | `az vm restart -g Resource_Group_25-27 -n reguler-kelompok-27-CD`, tunggu 2 menit, buka Riwayat/Admin | data lama masih ada |

Lalu buka dari HP lewat data seluler, supaya terbukti bisa diakses dari luar jaringanmu.

### Langkah 8b. (Opsional) Aktifkan halaman Statistik, Fase 7

Halaman `/statistik` menampilkan jumlah pemeriksaan anonim. Datanya dikirim ke Azure Function dan disimpan di Cosmos DB; tanpa langkah ini halaman menampilkan "Statistik belum aktif" dan aplikasi tetap jalan. Biaya demo diperkirakan kurang dari USD 1 per bulan (asumsi di `docs/riset/azure-fase7.md`, bukan angka sumber).

```bash
infra/rencana.sh | sed -n '/FASE 7/,$p'     # lihat resource dan biaya, setujui dulu
az functionapp list-flexconsumption-locations -o table   # japanwest harus ada
infra/40_statistik.sh                         # Storage + Cosmos DB + Function, tulis STATISTIK_* ke .env.produksi
infra/30_deploy.sh                            # salin .env.produksi baru ke VM dan restart aplikasi
```

Hasilnya tiga baris di `.env.produksi` (`STATISTIK_URL_EVENT`, `STATISTIK_URL_BACA`, `STATISTIK_KUNCI`; kunci tidak dicetak). Verifikasi: buka `https://<DOMAIN>/statistik`, lakukan satu pemeriksaan di halaman utama, tunggu agregasi (timer tiap 10 menit), lalu muat ulang halaman Statistik. Function berbiaya per pemakaian, jadi `90_hentikan.sh` tidak menyentuhnya; `99_hapus_semua.sh` menghapusnya (function app, plan, storage, Cosmos DB).

### Langkah 9. Setelah responsi: hemat biaya

```bash
infra/90_hentikan.sh
```

Perintah ini melakukan *deallocate* VM, sehingga biaya komputasi berhenti. Disk dan IP statis tetap ditagih. Untuk menyalakan lagi:

```bash
az vm start -g Resource_Group_25-27 -n reguler-kelompok-27-CD
```

Untuk menghapus semua resource CekDulu (hanya yang bertag `proyek=cekdulu`, dengan konfirmasi mengetik nama prefiks):

```bash
infra/99_hapus_semua.sh
```

### Masalah umum

| Gejala | Penyebab | Perbaikan |
|---|---|---|
| `30_deploy.sh` / `35_admin.sh`: "Run command ditolak" | peranmu belum boleh membuat Run Command, atau agen VM tidak sehat | Minta asprak izin `Microsoft.Compute/virtualMachines/runCommands/write`; cek `az vm get-instance-view -g Resource_Group_25-27 -n reguler-kelompok-27-CD --query instanceView.vmAgent.statuses` |
| Run Command lambat (±30 detik per panggilan, build pertama 10-15 menit) atau "belum selesai setelah N dtk" | Run Command diantre lewat agen VM; build image di VM B2ls lama | Normal; tunggu. Jika batas habis, lihat VM di portal: VM → Operations → Run command; naikkan `RC_BATAS_DEPLOY_DETIK` di `infra/_umum.sh` bila build memang lebih lama |
| "Skrip di VM gagal (state=Failed, exitCode=...)" | skrip di VM keluar dengan galat (git, compose, cabang belum ter-merge) | Baca keluaran yang dicetak tepat di atas galat; ulangi setelah diperbaiki, skrip aman diulang |
| Muncul peringatan "Run command ... belum terhapus" | koneksi putus saat penghapusan | `az vm run-command list -g Resource_Group_25-27 --vm-name reguler-kelompok-27-CD -o table`, lalu `az vm run-command delete ... -n <nama> --yes` |
| Deploy ditolak: "VM tidak berjalan" | VM masih deallocate (setelah `90_hentikan.sh`) | `az vm start -g Resource_Group_25-27 -n reguler-kelompok-27-CD` |
| Aturan `allow-ssh-pemilik` masih ada di NSG | NSG dibuat dengan versi lama skrip | `infra/10_jaringan.sh` atau `infra/15_ssh.sh tutup` menghapusnya |
| `30_deploy.sh`: "belum memuat berkas deploy" | `main` belum berisi hasil merge | Ulangi langkah 1 |
| cloud-init gagal | apt/Docker gagal dipasang | Portal: VM → Operations → Run command → RunShellScript, skrip `tail -80 /var/log/cloud-init-output.log` (lihat bagian di bawah tabel), atau debug interaktif |
| Browser: sertifikat tidak sah | Let's Encrypt belum menerbitkan | Run command `cd /home/deploy/cekdulu && runuser -u deploy -- docker compose --env-file .env.produksi -f deploy/compose.prod.yml logs --tail 50 caddy`; pastikan port 80 terbuka di NSG |
| `/healthz` tidak menjawab | container app gagal start | Sama seperti di atas, dengan `logs --tail 80 app` |
| Galat kuota/ukuran VM | kebijakan langganan | Ganti `UKURAN_VM` ke `Standard_B2ats_v2`, jalankan ulang `20_vm.sh` |

Semua skrip aman diulang setelah perbaikan.

### Mengelola VM dari portal (untuk asprak, tanpa SSH)

Siapa pun dengan peran yang cukup di RG bisa memeriksa VM tanpa kunci SSH dan tanpa mengubah NSG: portal Azure → Resource group `Resource_Group_25-27` → VM `reguler-kelompok-27-CD` → Operations → **Run command** → **RunShellScript**, tempel perintah, Run. Skrip berjalan sebagai root; keluaran dibatasi 4 KB terakhir. Contoh yang aman dibaca:

```bash
cd /home/deploy/cekdulu && runuser -u deploy -- docker compose --env-file .env.produksi -f deploy/compose.prod.yml ps
```

Jangan menempel isi `.env.produksi` atau password di kotak skrip portal: isinya tersimpan di riwayat Run Command. Gunakan `infra/30_deploy.sh` dan `infra/35_admin.sh`, yang mengirim rahasia sebagai protected parameter.

### Debug interaktif: buka SSH sementara

Untuk sesi yang butuh shell (bukan sekadar satu perintah), buka port 22 hanya dari IP publik kamu saat ini, lalu tutup lagi:

```bash
infra/15_ssh.sh buka
```

```bash
ssh -i ~/.ssh/id_rsa deploy@reguler-kelompok-27-cd.japanwest.cloudapp.azure.com
```

```bash
infra/15_ssh.sh tutup
```

`buka` mendeteksi IPv4 publikmu (`https://api.ipify.org`) dan membuat aturan NSG `allow-ssh-sementara` (TCP 22, sumber `<IP>/32`). Jawaban yang bukan IPv4 publik valid (IP privat, loopback, link-local, CGNAT 100.64/10, multicast, atau oktet berawalan nol) ditolak dan port 22 tetap tertutup. Sumbernya tidak pernah `*`, `0.0.0.0/0`, atau `Internet`. `tutup` menghapus aturan itu (dan aturan lama `allow-ssh-pemilik` bila masih ada). Cek kapan saja dengan `infra/15_ssh.sh status`. Jangan lupa `tutup` setelah selesai; `nc -vz -w 5 <IP> 22` harus gagal lagi.

## Skenario B: cadangan Vercel

Dipakai **hanya jika** skenario A belum selesai sebelum responsi. Fakta Vercel di bawah bersumber dari dokumentasi resmi, dirangkum di `docs/riset/vercel.md` (diakses 4 Des 2026). Jalur ini **belum pernah dicoba**.

### Yang perlu diketahui dulu

| Hal | Fakta Vercel | Akibatnya bagi CekDulu |
|---|---|---|
| Deteksi app | FastAPI dikenali otomatis dari `pyproject.toml`; entrypoint `app/main.py` dengan variabel `app` | Tidak perlu mengubah kode |
| Python | 3.12 bawaan | Sama dengan proyek |
| Ukuran paket | maksimal 500 MB (unzipped) | scikit-learn + scipy + OpenCV kemungkinan muat, tetapi belum diukur |
| Lifespan FastAPI | didukung | Model dimuat saat instance menyala (*cold start* beberapa detik) |
| Body request | maksimal 4,5 MB | Unggahan QR (≤2 MiB) aman |
| Sistem berkas | read-only kecuali `/tmp` | Aplikasi tidak menulis berkas, aman |
| Proses pekerja (`multiprocessing`) | **tidak disebut di dokumentasi** | Fitur **cek gambar QR berisiko gagal**; uji dulu |
| Database | tidak ada PostgreSQL bawaan; Neon (PostgreSQL terkelola) | Butuh akun Neon gratis |
| Region Hobby | `iad1` (AS timur) | Latensi dari Indonesia lebih tinggi |
| Paket Hobby | untuk penggunaan pribadi/non-komersial | Proyek kuliah sesuai |

**Konsekuensi untuk rubrik:** Vercel bukan Azure. Di skenario ini, sampaikan terus terang bahwa aplikasi untuk sementara di-host di Vercel. Bahan rubrik cloud dan jaringan tetap ada: rancangan topologi Azure, skrip `infra/` yang siap dijalankan dan sudah diuji, serta compose produksi yang sudah diuji di lokal.

### Langkah B1. Prasyarat

1. Langkah 1 skenario A (push, merge ke `main`, Pages) tetap wajib.
2. Buat akun Vercel (masuk dengan GitHub) di vercel.com. Pembuatan akun dan persetujuan izin GitHub dilakukan sendiri.
3. Buat akun Neon di neon.com, lalu buat proyek PostgreSQL (region terdekat, misalnya Singapura). Salin *connection string*-nya.

### Langkah B2. Siapkan database Neon dari laptop (±5 menit)

Ubah awalan connection string dari `postgresql://` menjadi `postgresql+psycopg://` (driver yang dipakai aplikasi). Pertahankan `?sslmode=require` di ujungnya. Lalu jalankan migrasi, isi artikel, daftarkan model, dan buat Admin memakai image lokal:

```bash
export URL_NEON='postgresql+psycopg://<user>:<password>@<host>/<db>?sslmode=require'
```

```bash
docker compose run --rm --no-deps -e DATABASE_URL="$URL_NEON" --entrypoint sh app -c 'alembic upgrade head && python -m app.tugas.isi_edukasi && python -m app.tugas.daftarkan_model'
```

```bash
docker compose run --rm --no-deps -e DATABASE_URL="$URL_NEON" --entrypoint python app -m app.tugas.buat_admin --username admin
```

### Langkah B3. Import proyek ke Vercel (±5 menit)

1. Vercel → Add New → Project → pilih repo `Jakiek/CekDulu` → branch `main`. Framework terdeteksi sebagai FastAPI.
2. Sebelum Deploy, isi Environment Variables:

| Variabel | Isi |
|---|---|
| `DATABASE_URL` | nilai `URL_NEON` di atas (dengan `+psycopg`) |
| `KUNCI_SESI_ADMIN` | `python3 -c "import secrets; print(secrets.token_urlsafe(48))"` |
| `LINGKUNGAN` | `produksi` |
| `BASE_URL_PUBLIK` | `https://<nama-proyek>.vercel.app` (isi setelah tahu domainnya, lalu Redeploy) |

3. Deploy. Kalau build gagal karena ukuran paket melebihi 500 MB, tambahkan variabel `VERCEL_ANALYZE_BUILD_OUTPUT=1` dan deploy ulang untuk melihat berkas terbesar.

### Langkah B4. Verifikasi

| Cek | Hasil yang benar |
|---|---|
| `https://<domain>/healthz` | `{"status":"ok"}` |
| Cek SMS hadiah palsu | putusan Bahaya, kata pemicu tampil |
| Cek pesan undangan `.apk` | Bahaya |
| Tentang Model | metrik tampil |
| Login `/admin/masuk` lalu Versi Model | dua versi tampil |
| Tab Gambar QR | **mungkin gagal** (lihat tabel di atas); jika gagal, peragakan QR dari laptop lokal |

### Masalah umum skenario B

| Gejala | Perbaikan |
|---|---|
| Halaman galat 500 di semua route | Buka Logs di dashboard Vercel; biasanya `DATABASE_URL` salah awalan atau tanpa `sslmode=require` |
| Respons 429 terus-menerus saat demo | Rate limit membaca IP proxy Vercel sehingga semua pengunjung berbagi satu kuota. Untuk demo, tambahkan `RATE_LIMIT_AKTIF=0` lalu Redeploy, dan kembalikan setelahnya |
| Login Admin 403 | `BASE_URL_PUBLIK` belum sama persis dengan domain Vercel |
| Permintaan pertama lambat (±10 detik) | *Cold start* memuat model; buka situsnya sekali sebelum presentasi |
| Cek QR galat/503 | Proses pekerja tidak didukung; peragakan QR dari lokal (`docker compose up`) |

## Cadangan terakhir: demo lokal

Jika kedua skenario gagal, demo berjalan dari laptop dengan `docker compose up` (langkah lengkap di [Panduan demo](panduan-demo.md)). Semua fitur, termasuk QR dan Admin, berjalan di lokal.
