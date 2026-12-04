#!/usr/bin/env bash
# Mencetak rencana resource yang akan dibuat beserta parameternya, untuk diajukan ke pemilik.
# TIDAK memanggil az dan tidak mengubah apa pun. Boleh dijalankan kapan saja.
# Memakai infra/parameter.env; jika belum ada, memakai parameter.env.example (nilai kosong
# ditampilkan sebagai <belum diisi>).
set -euo pipefail
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
if [ ! -f "${PARAMETER_ENV:-$DIR/parameter.env}" ]; then
  PARAMETER_ENV="$DIR/parameter.env.example"
  export PARAMETER_ENV
  printf '(parameter.env belum ada; menampilkan nilai dari parameter.env.example)\n\n'
fi
# shellcheck source=_umum.sh disable=SC1091
. "$DIR/_umum.sh"
muat_parameter

v() { printf '%s' "${1:-<belum diisi>}"; }

cat <<TEKS
RENCANA RESOURCE AZURE: CekDulu, 1 VM (rancangan §3 "Topologi Azure")
=====================================================================
Langganan        : $(v "${LANGGANAN:-}") (kosong = langganan aktif dari az account set)
Resource group   : $RESOURCE_GROUP  (SUDAH ADA, bersama kelompok lain; skrip tidak membuat/menghapus RG)
Lokasi           : $LOKASI
Tag semua resource: $TAG_PROYEK=$NILAI_PROYEK, pemilik=$(v "${PEMILIK:-}")

Resource yang dibuat (semua bertag di atas; nama berawalan "$NAMA_PREFIKS")
  1. VNet            $NAMA_VNET   $VNET_CIDR
                     (skrip memeriksa tumpang tindih dengan VNet lain di RG sebelum membuat)
  2. Subnet          $NAMA_SUBNET   $SUBNET_CIDR   (NSG $NAMA_NSG terpasang)
  3. NSG             $NAMA_NSG   terpasang di subnet DAN NIC
        allow 80/tcp   dari Internet                    (prioritas $PRIORITAS_HTTP)
        allow 443/tcp  dari Internet                    (prioritas $PRIORITAS_HTTPS)
        tanpa aturan allow lain; sisanya ditolak (DenyAllInbound bawaan). Port 22 TIDAK dibuka bawaan;
        infra/15_ssh.sh buka|tutup menambah/menghapus $NAMA_ATURAN_SSH (22 dari satu IPv4 /32,
        prioritas $PRIORITAS_SSH) hanya untuk debug interaktif
  4. IP publik       $NAMA_IP   Standard, statis, IPv4
                     nama DNS: $FQDN
  5. NIC             $NAMA_NIC   (subnet $NAMA_SUBNET, IP publik di atas, NSG $NAMA_NSG)
  6. VM              $NAMA_VM
        ukuran       $UKURAN_VM   (alternatif lebih murah: Standard_B2ats_v2)
        citra        Ubuntu 24.04 LTS ($CITRA_VM)
        disk OS      $NAMA_DISK   $UKURAN_DISK_GB GB $SKU_DISK, ikut terhapus bersama VM
        login        kunci SSH saja (password dimatikan), pengguna $USER_VM; port 22 tertutup
        kunci publik $(v "${KUNCI_SSH_PUBLIK:-}")
        cloud-init   Docker Engine + compose plugin (repo resmi Docker), swap 2 GB, chrony (NTP),
                     unattended-upgrades; pengguna $USER_VM masuk grup docker.
                     Tanpa firewall host (alasan di infra/cloud-init.yaml).

Port dari Internet : hanya 80/443 (Caddy). 22 tertutup; VM dikelola lewat Azure Run Command
                     (RBAC langganan; peran kamu perlu izin runCommands/write), bukan SSH.
Tertutup dari luar : 5432 (PostgreSQL) dan 8000 (uvicorn): tidak di-publish ke host sama sekali.

Aplikasi (30_deploy.sh)
  repo   : $REPO_URL (cabang $REPO_BRANCH)
  lewat  : Azure Run Command (rahasia .env.produksi sebagai protected parameter, run command dihapus setelah selesai)
  jalan  : docker compose --env-file .env.produksi -f deploy/compose.prod.yml up -d --build
  alamat : https://$FQDN/  (HTTPS Let's Encrypt otomatis oleh Caddy)

Urutan perintah (dijalankan setelah daftar resource disetujui)
  az login ; az account set --subscription <langganan>
  [opsional] infra/00_budget.sh   (pengawasan biaya langganan lab diurus asprak, jadi tidak wajib;
                                   anggaran RG bersama ikut menghitung biaya kelompok lain kecuali
                                   memakai filter tag, yang hanya akurat setelah resource bertag ada)
  infra/10_jaringan.sh -> infra/20_vm.sh -> infra/30_deploy.sh -> infra/35_admin.sh --username <nama>
  [debug]  infra/15_ssh.sh buka -> ssh -> infra/15_ssh.sh tutup   (22 dari IPv4 kamu /32, sementara)
  [opsional, Fase 7] infra/40_statistik.sh   (lihat bagian FASE 7 di bawah)
  hentikan sementara : infra/90_hentikan.sh      (deallocate; disk dan IP statis tetap ditagih)
  hapus penuh        : infra/99_hapus_semua.sh   (hanya resource bertag; RG tidak dihapus)

Biaya
  VM ($UKURAN_VM)            : [placeholder: harga dari Azure Pricing Calculator]
  Disk $SKU_DISK $UKURAN_DISK_GB GB  : [placeholder: harga dari Azure Pricing Calculator]
  IP publik Standard statis  : [placeholder: harga dari Azure Pricing Calculator]
  VNet, subnet, NSG, NIC     : [placeholder: konfirmasi di Azure Pricing Calculator]
  Saat VM di-deallocate, biaya komputasi berhenti; disk dan IP publik statis tetap ditagih.
TEKS

cat <<TEKS

FASE 7 (OPSIONAL): statistik anonim, infra/40_statistik.sh   [riset: docs/riset/azure-fase7.md]
=====================================================================
Semua resource bertag $TAG_PROYEK=$NILAI_PROYEK, pemilik=$(v "${PEMILIK:-}") (dipasang dengan az tag update setelah dibuat).
  7. Storage Account  $NAMA_STORAGE   Standard_LRS, StorageV2, TLS 1.2, tanpa akses blob publik, HTTPS saja
                      (nama diturunkan dari prefiks tanpa strip + "func"; tampung paket deploy dan koordinasi timer)
  8. Cosmos DB        $NAMA_COSMOS   NoSQL, serverless (EnableServerless), Session, TLS 1.2, $LOKASI
        database $NAMA_DB_COSMOS; container $WADAH_EVENTS (TTL $TTL_EVENTS_DETIK detik = 90 hari) dan $WADAH_STATISTIK
        kunci partisi $KUNCI_PARTISI; tanpa throughput terprovisi
  9. Function App     $NAMA_FUNC   Flex Consumption, $RUNTIME_FUNC $VERSI_RUNTIME_FUNC, tanpa Application Insights, HTTPS saja
        plan Flex dibuat otomatis oleh Azure, ikut diberi tag
        fungsi: event_ingest (POST /api/$RUTE_EVENT), agregasi_harian (timer tiap 10 menit),
                statistik_baca (GET /api/$RUTE_BACA); keduanya HTTP memakai function key
  App settings Function: COSMOS_ENDPOINT, COSMOS_KEY, COSMOS_DB (kunci lewat berkas sementara, tidak dicetak)
  Keluaran lokal: tiga baris di .env.produksi: STATISTIK_URL_EVENT, STATISTIK_URL_BACA, STATISTIK_KUNCI
  Tanpa NSG/VNet: ketiganya layanan PaaS publik; Function dilindungi function key dan HTTPS.
  Function ditagih per pemakaian, jadi infra/90_hentikan.sh tidak menyentuhnya.
  Hapus: infra/99_hapus_semua.sh (urutan: function app, plan, storage, Cosmos DB).

Biaya Fase 7 (japanwest, USD; Azure Retail Prices API, diakses 4 Des 2026; docs/riset/azure-fase7.md)
  Functions Flex (on demand): hibah 100.000 GB-s dan 250.000 eksekusi per bulan (per langganan berbayar);
      sesudahnya 0,000026 per GB-s dan 0,000004 per 10 eksekusi
  Cosmos DB serverless      : 0,285 per 1 juta RU; penyimpanan 0,2825 per GB per bulan [tarif serverless belum terverifikasi]
  Storage Hot LRS           : 0,02 per GB per bulan; tulis 0,05 per 10.000; baca 0,004 per 10.000
  Perkiraan demo (<10.000 event/bulan, ASUMSI di riset, bukan angka sumber): sekitar 0,59 per bulan;
      tanpa hibah Functions sekitar 1,3 per bulan. Application Insights tidak dibuat (tidak dihitung).
  Cek sebelum membuat: az functionapp list-flexconsumption-locations -o table
      (Flex di japanwest terdaftar di dokumentasi, belum diverifikasi di langganan lab)
TEKS

# Peringatan parameter yang masih kosong.
KOSONG=""
for k in PEMILIK KUNCI_SSH_PUBLIK; do
  [ -n "${!k:-}" ] || KOSONG="$KOSONG $k"
done
[ -z "$KOSONG" ] || printf '\nParameter wajib yang belum diisi:%s\n' "$KOSONG"
