# Infra Azure CekDulu (1 VM)

Skrip Azure CLI untuk men-deploy CekDulu ke **satu VM** Ubuntu 24.04 (Docker Compose: Caddy + aplikasi + PostgreSQL). Desainnya ada di `docs/rancangan/CekDulu_Senpro.md` §3 "Topologi Azure". Skrip dijalankan setelah daftar resource dan biayanya disetujui.

## Aturan RG bersama

Langganan lab memberi peran "Praktikan" pada satu resource group bersama (`Resource_Group_25-27`) yang juga berisi resource kelompok lain. Karena itu:

- Skrip **tidak membuat dan tidak pernah menghapus RG**. RG harus sudah ada (diperiksa dengan `az group show`, hanya membaca).
- Semua nama resource berawalan `NAMA_PREFIKS` (bawaan `reguler-kelompok-27-CD`) dan semua resource bertag `proyek=cekdulu`, `pemilik=<PEMILIK>`.
- Skrip menolak mengubah resource bernama sama yang tidak bertag `proyek=cekdulu`.
- `99_hapus_semua.sh` hanya menghapus resource bertag, memakai ID dari hasil filter tag.
- `10_jaringan.sh` memeriksa address space `10.20.0.0/16` terhadap semua VNet lain di RG (misalnya `10.25.0.0/16` dan `172.16.0.0/16`) dan berhenti jika tumpang tindih.

## Prasyarat

1. `az login`, lalu `az account set --subscription <langganan>` (atau isi `LANGGANAN` di parameter).
2. `cp infra/parameter.env.example infra/parameter.env`, isi `PEMILIK`, `IP_PEMILIK` (cek `curl -4 ifconfig.me`), dan `KUNCI_SSH_PUBLIK`. File ini gitignored.
3. `cp .env.produksi.example .env.produksi`, isi semua nilainya (perintah pembuat rahasia ada di komentar berkas). `DOMAIN` harus `<DNS_LABEL>.<LOKASI>.cloudapp.azure.com`. `30_deploy.sh` menolak jalan jika `DOMAIN` atau `BASE_URL_PUBLIK` tidak cocok dengan parameter.
4. **Cabang yang akan di-deploy (`REPO_BRANCH`, bawaan `main`) harus sudah di-push ke GitHub dan memuat `deploy/`, `docker/entrypoint.sh` baru, dan `infra/`.** Push dijalankan pemilik. `30_deploy.sh` men-clone repo publik di VM, dan berhenti dengan galat "branch belum memuat berkas deploy; push/merge dulu" jika `deploy/compose.prod.yml` atau `--proxy-headers` di entrypoint belum ada.
5. Kunci SSH: `ssh-keygen -t ed25519` bila belum punya. Kunci privat harus se-path dengan kunci publik tanpa `.pub`.

## Urutan langkah

```bash
infra/rencana.sh          # cetak rencana resource + parameter, tanpa az (untuk diajukan ke pemilik)
infra/00_budget.sh        # OPSIONAL, lihat di bawah
infra/10_jaringan.sh      # VNet, subnet, NSG (tanpa RG)
infra/20_vm.sh            # IP publik statis + DNS, NIC, VM (cloud-init)
infra/30_deploy.sh        # clone repo, salin .env.produksi, compose up, tunggu /healthz
infra/40_statistik.sh     # OPSIONAL (Fase 7): Storage + Cosmos DB + Function, tulis STATISTIK_* ke .env.produksi
```

Tiap langkah bisa diulang (idempoten sebisanya) dan diperiksa satu per satu. `infra/*.sh` memakai `set -euo pipefail`.

### Budget alert (opsional)

`00_budget.sh` opsional. Pengawasan biaya langganan lab diurus asprak, jadi skrip lain tidak mensyaratkannya. Jika dijalankan, ia membuat budget bulanan dengan notifikasi email pada 50%, 80%, dan 100% biaya aktual lewat `az rest` ke API `Microsoft.Consumption/budgets` (versi `2023-05-01`; dipilih karena mendukung filter tag dan daftar notifikasi).

- `BUDGET_CAKUPAN=rg` (bawaan) memasang di RG; `langganan` di seluruh langganan.
- RG ini dipakai bersama, jadi budget RG tanpa filter ikut menghitung biaya kelompok lain. `BUDGET_FILTER_TAG=1` (bawaan) membatasi hanya ke `proyek=cekdulu`. Keterbatasannya: tag baru muncul di data biaya setelah resource bertag ada dan datanya masuk (bisa berjam-jam), dan biaya resource tanpa tag tidak terhitung.
- Jika izin menolak, skrip mencetak instruksi portal dan berhenti. Setelah membuat budget di portal, jalankan `00_budget.sh --manual` (harus mengetik kalimat konfirmasi). `infra/.budget_ok` hanya catatan lokal.

### Statistik anonim, Fase 7 (opsional): `40_statistik.sh`

Membuat layanan di belakang halaman `/statistik`: Storage Account, Cosmos DB for NoSQL (serverless), dan Azure Function (Flex Consumption, Python 3.12) dari folder `functions/`. Tidak ada VNet/NSG; ketiganya layanan PaaS publik, dan Function dilindungi function key serta HTTPS. Riset paket, perintah, dan harga: `docs/riset/azure-fase7.md`.

| Resource | Nama (turunan `NAMA_PREFIKS`) | Catatan |
|---|---|---|
| Storage | `regulerkelompok27cdfunc` (prefiks tanpa strip + `func`; timpa lewat `NAMA_STORAGE`) | Standard_LRS, StorageV2, TLS 1.2, tanpa akses blob publik, HTTPS saja |
| Cosmos DB | `<prefiks-huruf-kecil>-cosmos` | serverless, Session, TLS 1.2, database `cekdulu`; container `events` (TTL 90 hari) dan `statistik`, kunci partisi `/tanggal` |
| Function App | `<prefiks-huruf-kecil>-func` | Flex Consumption, tanpa Application Insights, HTTPS saja; plan Flex otomatis ikut diberi tag |

Urutan perintah `az`: `storage account show/create` -> `tag update` -> `cosmosdb show/create` -> `tag update` -> `cosmosdb sql database/container show/create` -> `functionapp show/create` -> `tag update` (function app dan plan) -> `cosmosdb keys list` -> `functionapp config appsettings set` (`COSMOS_ENDPOINT`, `COSMOS_KEY`, `COSMOS_DB`) -> `functionapp deployment source config-zip --build-remote true` -> `functionapp keys list` -> tulis `.env.produksi`.

- **Idempoten**: tiap resource dicek dulu; `pastikan_boleh_ubah` menolak nama yang sudah dipakai resource tanpa tag `proyek=cekdulu`. Tag dipasang dengan `az tag update --operation Merge` setelah create (bukan `--tags`; alasan sama dengan `20_vm.sh`).
- **Rahasia**: kunci Cosmos dikirim lewat berkas sementara izin 600 (`--settings @berkas`), bukan argumen perintah; function key ditulis ke `.env.produksi` lewat berkas sementara izin 600 lalu `mv`. Tidak ada kunci yang dicetak. Baris lain di `.env.produksi` dipertahankan.
- **Keluaran**: `STATISTIK_URL_EVENT=https://<host>/api/event`, `STATISTIK_URL_BACA=https://<host>/api/statistik`, `STATISTIK_KUNCI=<host default key>`. Route diambil dari `RUTE_EVENT` dan `RUTE_BACA` di `_umum.sh` dan diperiksa terhadap `functions/function_app.py` (nama fungsi `event_ingest`/`statistik_baca` bukan bagian URL).
- **Deploy kode**: zip `functions/` dibuat tanpa `__pycache__`, `.venv`, `local.settings.json`, `.env*`, dan `tests/`; syaratnya `functions/function_app.py` dan `functions/requirements.txt` ada.
- **Setelah selesai**, jalankan `infra/30_deploy.sh` lagi supaya VM menerima `.env.produksi` baru (compose sudah meneruskan variabel `STATISTIK_*` ke aplikasi).
- **Tidak ikut dihentikan** oleh `90_hentikan.sh`: ditagih per pemakaian. Perkiraan biaya demo di riset: kurang dari USD 1 per bulan (asumsi, bukan angka sumber). Hapus lewat `99_hapus_semua.sh`.
- Sebelum menjalankan, cek `az functionapp list-flexconsumption-locations -o table` (japanwest terdaftar di dokumentasi, belum diverifikasi di langganan lab). `infra/rencana.sh` mencetak rencana dan biayanya.

## Verifikasi setelah deploy

Dari komputer lain (bukan VM), dengan `IP` dan `FQDN` dari keluaran `20_vm.sh`:

```bash
curl -fsS https://$FQDN/healthz              # {"status":"ok"}
curl -sI http://$FQDN/ | head -1             # 308, dialihkan ke HTTPS
nc -vz -w 5 $IP 5432                         # HARUS GAGAL (PostgreSQL tidak di-publish)
nc -vz -w 5 $IP 8000                         # HARUS GAGAL (uvicorn tidak di-publish)
nc -vz -w 5 $IP 22                           # hanya berhasil dari IP_PEMILIK
```

Di VM: `docker compose --env-file .env.produksi -f deploy/compose.prod.yml ps` hanya menampilkan port di service `caddy`. Setelah `sudo reboot`, semua container kembali sendiri (`restart: unless-stopped`) dan data PostgreSQL tetap ada (volume `pgdata`).

Membuat akun Admin (password lewat prompt, tidak lewat argumen):

```bash
ssh -t -i <kunci-privat> deploy@<FQDN> \
  'cd ~/cekdulu && docker compose --env-file .env.produksi -f deploy/compose.prod.yml exec app python -m app.tugas.buat_admin --username <nama>'
```

## Menghentikan dan menghapus

- `infra/90_hentikan.sh`: *deallocate* hanya VM CekDulu (dicari berdasarkan nama dan tag). Biaya komputasi berhenti; **disk OS dan IP publik statis tetap ditagih**. Nyalakan lagi dengan `az vm start -g <RG> -n <NAMA_PREFIKS>`.
- `infra/99_hapus_semua.sh`: menampilkan daftar resource bertag lalu meminta mengetik `NAMA_PREFIKS`. Urutan hapus: VM, NIC, disk, IP publik, VNet, NSG, lalu (Fase 7, jika ada) function app, App Service plan, storage, Cosmos DB. RG tidak dihapus. Data PostgreSQL dan data statistik ikut hilang. Nama Storage tanpa strip diterima jika sama dengan `NAMA_STORAGE`; plan Flex (namanya dipilih Azure) diterima hanya jika bertag dan dipakai function app berprefiks yang ikut dihapus.

## Biaya

[placeholder: harga dari Azure Pricing Calculator] untuk VM `Standard_B2ls_v2` (alternatif lebih murah: `Standard_B2ats_v2`), disk Standard SSD 30 GB, dan IP publik Standard statis. Tidak ada angka harga di repo ini sampai diisi dari sumber primer.

## Keputusan desain

- **NSG di subnet dan NIC.** Aturan identik; lalu lintas harus lolos keduanya. NSG ke NIC dipasang di `20_vm.sh` (NIC baru ada di sana). Hanya TCP 22 (dari `IP_PEMILIK/32`), 80, dan 443 yang diizinkan; sisanya ditolak aturan bawaan.
- **Tanpa firewall host.** NSG sudah menutup port. Docker menulis iptables sendiri sehingga `ufw` tidak melindungi port container; yang melindungi adalah tidak adanya `ports:` pada `app` dan `db` (dijaga `tests/unit/test_infra.py`).
- **Dua jaringan Docker.** `web` (172.28.0.0/24; Caddy di `172.28.0.10`, app) punya jalan keluar untuk ACME dan analisis tautan; `data` (172.28.1.0/24, `internal`) hanya app dan db, sehingga PostgreSQL tidak bisa keluar ke Internet.
- **HSTS 1 hari, tanpa `preload`.** Domain `cloudapp.azure.com` bukan milik kita; masa singkat membatasi kerugian jika HTTPS bermasalah. Naikkan setelah stabil.
- **Log Caddy menyamarkan `/h/<token>`** (path dan header Referer) di log akses dan log galat. Log uvicorn sudah memakai filter yang sama di `app/keamanan_http.py`.
- **Tanpa autentikasi password SSH**, login hanya dengan kunci. Kunci host dipercaya saat sambungan pertama (`StrictHostKeyChecking=accept-new`).
- **Metadata Azure ditutup dari container.** `cloud-init.yaml` memasang aturan `iptables` di rantai `DOCKER-USER` (lewat unit systemd `cekdulu-blok-metadata.service`, persisten setelah reboot) yang menjatuhkan lalu lintas container ke `169.254.169.254` dan `168.63.129.16`, kecuali port 53 (udp dan tcp) ke `168.63.129.16` yang tetap dibuka karena itu juga resolver DNS Azure. Pelindung SSRF aplikasi (`app/services/jaringan_aman.py`) sudah menolak keduanya; ini lapis kedua. VM dibuat tanpa managed identity (tanpa `--assign-identity`).
- **Sidik jari kunci GPG Docker diperiksa** di `cloud-init.yaml` sebelum repo apt ditulis; tidak cocok berarti pemasangan berhenti.
- **Bash 3.2 (macOS)** didukung. `tests/unit/test_infra.py` menjalankan `99_hapus_semua.sh` dengan `az` palsu di PATH (daftar resource campuran: milik CekDulu, kelompok lain, tag pemilik sama tanpa `proyek`, prefiks salah) dan memastikan hanya milik CekDulu yang dihapus serta konfirmasi salah tidak menghapus apa pun. Skrip lain diuji kering dengan `az` palsu secara manual.
- **`20_vm.sh` aman diulang** setelah terputus, selama VM sudah bertag: disk OS diberi tag lewat ID dari VM-nya, dan nama disk hanya diperiksa jika VM belum ada. Jika skrip terputus tepat setelah `az vm create` dan sebelum `az tag update`, VM ada tanpa tag dan run ulang ditolak; pasang tag manual dengan `az tag update --resource-id <ID VM> --operation Merge --tags proyek=cekdulu pemilik=<NIU>`, lalu ulangi.

## Validasi tanpa membuat resource

```bash
docker run --rm -v "$PWD":/mnt -w /mnt koalaman/shellcheck:stable infra/*.sh docker/entrypoint.sh
docker compose -f deploy/compose.prod.yml --env-file .env.produksi config -q
docker run --rm -v "$PWD/deploy":/etc/caddy -e DOMAIN=contoh.local caddy:2.11.9 caddy validate --config /etc/caddy/Caddyfile
```

Berkas `infra/cloud-init.yaml` divalidasi dengan `cloud-init schema --config-file infra/cloud-init.yaml` (paket `cloud-init` di Ubuntu 24.04).
