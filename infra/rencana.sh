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
        allow 22/tcp   dari $(v "${IP_PEMILIK:-}")/32   (prioritas $PRIORITAS_SSH)
        allow 80/tcp   dari Internet                    (prioritas $PRIORITAS_HTTP)
        allow 443/tcp  dari Internet                    (prioritas $PRIORITAS_HTTPS)
        tanpa aturan allow lain; sisanya ditolak (DenyAllInbound bawaan)
  4. IP publik       $NAMA_IP   Standard, statis, IPv4
                     nama DNS: $FQDN
  5. NIC             $NAMA_NIC   (subnet $NAMA_SUBNET, IP publik di atas, NSG $NAMA_NSG)
  6. VM              $NAMA_VM
        ukuran       $UKURAN_VM   (alternatif lebih murah: Standard_B2ats_v2)
        citra        Ubuntu 24.04 LTS ($CITRA_VM)
        disk OS      $NAMA_DISK   $UKURAN_DISK_GB GB $SKU_DISK, ikut terhapus bersama VM
        login        kunci SSH saja (password dimatikan), pengguna $USER_VM
        kunci publik $(v "${KUNCI_SSH_PUBLIK:-}")
        cloud-init   Docker Engine + compose plugin (repo resmi Docker), swap 2 GB, chrony (NTP),
                     unattended-upgrades; pengguna $USER_VM masuk grup docker.
                     Tanpa firewall host (alasan di infra/cloud-init.yaml).

Port dari Internet : hanya 80/443 (Caddy). 22 hanya dari IP pemilik.
Tertutup dari luar : 5432 (PostgreSQL) dan 8000 (uvicorn): tidak di-publish ke host sama sekali.

Aplikasi (30_deploy.sh)
  repo   : $REPO_URL (cabang $REPO_BRANCH)
  jalan  : docker compose --env-file .env.produksi -f deploy/compose.prod.yml up -d --build
  alamat : https://$FQDN/  (HTTPS Let's Encrypt otomatis oleh Caddy)

Urutan perintah (dijalankan orchestrator setelah pemilik setuju)
  az login ; az account set --subscription <langganan>
  [opsional] infra/00_budget.sh   (pengawasan biaya langganan lab diurus asprak, jadi tidak wajib;
                                   anggaran RG bersama ikut menghitung biaya kelompok lain kecuali
                                   memakai filter tag, yang hanya akurat setelah resource bertag ada)
  infra/10_jaringan.sh -> infra/20_vm.sh -> infra/30_deploy.sh
  hentikan sementara : infra/90_hentikan.sh      (deallocate; disk dan IP statis tetap ditagih)
  hapus penuh        : infra/99_hapus_semua.sh   (hanya resource bertag; RG tidak dihapus)

Biaya
  VM ($UKURAN_VM)            : [placeholder: harga dari Azure Pricing Calculator]
  Disk $SKU_DISK $UKURAN_DISK_GB GB  : [placeholder: harga dari Azure Pricing Calculator]
  IP publik Standard statis  : [placeholder: harga dari Azure Pricing Calculator]
  VNet, subnet, NSG, NIC     : [placeholder: konfirmasi di Azure Pricing Calculator]
  Saat VM di-deallocate, biaya komputasi berhenti; disk dan IP publik statis tetap ditagih.
TEKS

# Peringatan parameter yang masih kosong.
KOSONG=""
for k in PEMILIK IP_PEMILIK KUNCI_SSH_PUBLIK; do
  [ -n "${!k:-}" ] || KOSONG="$KOSONG $k"
done
[ -z "$KOSONG" ] || printf '\nParameter wajib yang belum diisi:%s\n' "$KOSONG"
