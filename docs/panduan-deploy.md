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
   │ 80/443  (22 hanya dari IP-mu)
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

4. Kunci SSH. Mac ini sudah punya `~/.ssh/id_rsa.pub` (RSA 2048), yang diterima Azure. Kalau ingin kunci baru:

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

```bash
curl -4 ifconfig.me
```

Isi di `infra/parameter.env`:

| Variabel | Isi |
|---|---|
| `LANGGANAN` | `DTETI-LabIT` |
| `PEMILIK` | NIU, misalnya `543697` |
| `IP_PEMILIK` | hasil `curl -4 ifconfig.me` (tanpa `/32`) |
| `KUNCI_SSH_PUBLIK` | `~/.ssh/id_rsa.pub` (atau `~/.ssh/id_ed25519.pub`) |
| `REPO_BRANCH` | `main` (setelah merge di langkah 1) |
| sisanya | biarkan bawaan; kosongkan semua `BUDGET_*` |

Penting: SSH hanya dibuka untuk `IP_PEMILIK`. Kalau kamu pindah jaringan (Wi-Fi kampus ↔ hotspot HP), IP berubah dan SSH ditolak. Aplikasinya sendiri (80/443) tetap bisa dibuka dari mana pun. Cara memperbarui IP ada di bagian [Masalah umum](#masalah-umum).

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

Membuat `reguler-kelompok-27-CD-vnet` (10.20.0.0/16), subnet `snet-app` (10.20.1.0/24), dan NSG dengan tiga aturan izin: 80 dan 443 dari Internet, 22 dari `IP_PEMILIK/32`. Skrip berhenti jika 10.20.0.0/16 bertabrakan dengan VNet kelompok lain di RG.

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

Skrip ini:

1. menunggu cloud-init selesai;
2. meng-clone repo publik di VM dan mengecek berkas `deploy/` sudah ada di branch;
3. menyalin `.env.produksi` dengan izin 600 (lewat SSH, tidak lewat git);
4. menjalankan `docker compose up -d --build` (Caddy, app, PostgreSQL);
5. menunggu `/healthz` menjawab.

Saat container app menyala, entrypoint menjalankan migrasi database, mengisi artikel edukasi, dan mendaftarkan versi model.

### Langkah 7. Buat akun Admin

Password diketik di prompt, tidak pernah ditulis di perintah:

```bash
ssh -t -i ~/.ssh/id_rsa deploy@reguler-kelompok-27-cd.japanwest.cloudapp.azure.com 'cd ~/cekdulu && docker compose --env-file .env.produksi -f deploy/compose.prod.yml exec app python -m app.tugas.buat_admin --username admin'
```

### Langkah 8. Verifikasi (bukti untuk presentasi)

Jalankan dari laptop. Ambil tangkapan layar setiap hasilnya untuk PPT.

| Cek | Perintah | Hasil yang benar |
|---|---|---|
| Aplikasi hidup | `curl -fsS https://reguler-kelompok-27-cd.japanwest.cloudapp.azure.com/healthz` | `{"status":"ok"}` |
| HTTP dialihkan ke HTTPS | `curl -sI http://reguler-kelompok-27-cd.japanwest.cloudapp.azure.com/ \| head -1` | `308` |
| Sertifikat sah | buka URL di browser | ikon gembok tanpa peringatan |
| PostgreSQL tertutup | `nc -vz -w 5 <IP> 5432` | gagal/timeout |
| uvicorn tertutup | `nc -vz -w 5 <IP> 8000` | gagal/timeout |
| Data bertahan | `ssh ... 'sudo reboot'`, tunggu 2 menit, buka Riwayat/Admin | data lama masih ada |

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
| `ssh: connect ... timed out` | IP laptop berubah | Perbarui aturan SSH (NSG yang sama terpasang di subnet dan NIC): `az network nsg rule update -g Resource_Group_25-27 --nsg-name reguler-kelompok-27-CD-nsg -n allow-ssh-pemilik --source-address-prefixes $(curl -4s ifconfig.me)/32`, lalu samakan `IP_PEMILIK` di `infra/parameter.env` |
| `30_deploy.sh`: "belum memuat berkas deploy" | `main` belum berisi hasil merge | Ulangi langkah 1 |
| cloud-init gagal | apt/Docker gagal dipasang | `ssh ... 'sudo tail -80 /var/log/cloud-init-output.log'` |
| Browser: sertifikat tidak sah | Let's Encrypt belum menerbitkan | `ssh ... 'cd ~/cekdulu && docker compose --env-file .env.produksi -f deploy/compose.prod.yml logs --tail 50 caddy'`; pastikan port 80 terbuka di NSG |
| `/healthz` tidak menjawab | container app gagal start | `... logs --tail 80 app` |
| Galat kuota/ukuran VM | kebijakan langganan | Ganti `UKURAN_VM` ke `Standard_B2ats_v2`, jalankan ulang `20_vm.sh` |

Semua skrip aman diulang setelah perbaikan.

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
