#!/usr/bin/env bash
# Fungsi dan nilai bersama untuk skrip infra/. Tidak dijalankan langsung: di-`source` oleh
# 00_budget.sh ... 99_hapus_semua.sh dan rencana.sh.
#
# Aturan penting (langganan lab, RG bersama dengan kelompok lain):
#   - Skrip TIDAK PERNAH membuat atau menghapus resource group. RG harus sudah ada.
#   - Semua resource CekDulu diberi tag proyek=cekdulu dan pemilik=<PEMILIK>.
#   - Skrip tidak mengubah resource yang namanya sudah dipakai tanpa tag proyek=cekdulu.
#   - Penghapusan hanya untuk resource bertag proyek=cekdulu, lewat ID hasil filter tag.
# shellcheck disable=SC2034  # variabel diturunkan di sini dan dipakai skrip yang meng-source

DIR_INFRA="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BERKAS_PARAMETER="${PARAMETER_ENV:-$DIR_INFRA/parameter.env}"
BERKAS_BUDGET_OK="$DIR_INFRA/.budget_ok"

# ---- Konstanta (sumber: rancangan §3 "Topologi Azure" dan brief Fase 4) -----------------------
VNET_CIDR="10.20.0.0/16"          # rancangan §3
SUBNET_CIDR="10.20.1.0/24"        # rancangan §3
NAMA_SUBNET="snet-app"            # rancangan §3
USER_VM="deploy"                  # harus sama dengan infra/cloud-init.yaml
TAG_PROYEK="proyek"
NILAI_PROYEK="cekdulu"
# Citra Ubuntu 24.04 LTS Gen2 dari Canonical (brief: "Ubuntu 24.04 LTS").
CITRA_VM="Canonical:ubuntu-24_04-lts:server:latest"
# Standard SSD, ukuran kecil. 30 GB = ukuran bawaan citra Ubuntu di Azure.
# [placeholder: ukuran disk final; naikkan jika data PostgreSQL/log membutuhkan]
SKU_DISK="StandardSSD_LRS"
# Prioritas aturan NSG: hanya urutan evaluasi (lebih kecil dahulu), bukan ambang. Tidak ada aturan
# allow lain, dan aturan bawaan DenyAllInbound menolak sisanya.
PRIORITAS_SSH=100
PRIORITAS_HTTP=110
PRIORITAS_HTTPS=120
# ---- Fase 7: statistik anonim (Functions + Cosmos + Storage) -------------------------------------
# Sumber: brief Fase 7, functions/README.md dan functions/function_app.py, docs/riset/azure-fase7.md.
NAMA_DB_COSMOS="cekdulu"          # functions/README.md ("database cekdulu")
WADAH_EVENTS="events"             # functions/README.md
WADAH_STATISTIK="statistik"       # functions/README.md
KUNCI_PARTISI="/tanggal"          # functions/README.md ("partition key /tanggal")
# TTL bawaan container events: 90 hari x 86400 detik = 7.776.000. Alasan privasi (event anonim tak
# disimpan selamanya) dan biaya penyimpanan. Sumber: brief Fase 7. Cosmos menghapus dokumen yang
# lebih tua dari ini sejak diubah terakhir; dokumen `statistik` (agregat harian) tidak kedaluwarsa.
TTL_EVENTS_DETIK=7776000
RUNTIME_FUNC="python"             # docs/riset/azure-fase7.md bagian 1.5
VERSI_RUNTIME_FUNC="3.12"         # docs/riset/azure-fase7.md bagian 1.3 (Python 3.12 didukung di Flex)
# Route HTTP di functions/function_app.py (@app.route(route=...)). Nama FUNGSI-nya event_ingest dan
# statistik_baca, tetapi URL memakai route, bukan nama fungsi. 40_statistik.sh memeriksa
# kecocokannya dengan function_app.py sebelum mengubah apa pun.
RUTE_EVENT="event"
RUTE_BACA="statistik"
# Versi API Consumption/budgets. Sumber: Microsoft Learn, "Budgets - Create Or Update"
# (rest-consumption-2023-05-01), dibaca 3 Des 2026.
API_BUDGET="2023-05-01"

log() { printf '==> %s\n' "$*"; }
peringatan() { printf 'PERINGATAN: %s\n' "$*" >&2; }
galat() { printf 'GALAT: %s\n' "$*" >&2; exit 1; }

muat_parameter() {
  [ -f "$BERKAS_PARAMETER" ] || galat "Berkas parameter tidak ada: $BERKAS_PARAMETER
Salin dulu: cp infra/parameter.env.example infra/parameter.env, lalu isi."
  # Berkas ini dieksekusi sebagai shell: hanya isi dengan nilai sendiri (VAR=nilai).
  set -a
  # shellcheck disable=SC1090
  . "$BERKAS_PARAMETER"
  set +a
  RESOURCE_GROUP="${RESOURCE_GROUP:-Resource_Group_25-27}"
  LOKASI="${LOKASI:-japanwest}"
  UKURAN_VM="${UKURAN_VM:-Standard_B2ls_v2}"
  NAMA_PREFIKS="${NAMA_PREFIKS:-cekdulu}"
  UKURAN_DISK_GB="${UKURAN_DISK_GB:-30}"
  REPO_URL="${REPO_URL:-https://github.com/Jakiek/CekDulu}"
  REPO_BRANCH="${REPO_BRANCH:-main}"
  BUDGET_NAMA="${BUDGET_NAMA:-${NAMA_PREFIKS}-budget}"
  BUDGET_CAKUPAN="${BUDGET_CAKUPAN:-rg}"
  # Filter tag aktif bawaan: RG ini dipakai bersama, biaya VM kelompok lain tak boleh ikut dihitung.
  BUDGET_FILTER_TAG="${BUDGET_FILTER_TAG:-1}"
  turunkan_nama
}

# Semua nama resource memakai prefiks supaya tidak bentrok dengan resource kelompok lain di RG.
turunkan_nama() {
  NAMA_VNET="${NAMA_PREFIKS}-vnet"
  NAMA_NSG="${NAMA_PREFIKS}-nsg"
  NAMA_IP="${NAMA_PREFIKS}-ip"
  NAMA_NIC="${NAMA_PREFIKS}-nic"
  NAMA_VM="${NAMA_PREFIKS}"
  # Nama resource Azure boleh huruf besar. Hostname Linux dan DNS label harus huruf kecil.
  NAMA_HOST="$(printf %s "$NAMA_PREFIKS" | tr '[:upper:]' '[:lower:]')"  # bash 3.2 (macOS) tak punya ${x,,}
  DNS_LABEL="${DNS_LABEL:-$NAMA_HOST}"
  NAMA_DISK="${NAMA_PREFIKS}-osdisk"
  # Fase 7. Nama Storage hanya huruf kecil+angka (3-24), jadi strip dibuang dari prefiks; bisa
  # ditimpa NAMA_STORAGE di parameter.env bila bentrok atau terlalu panjang (divalidasi 40_statistik.sh).
  NAMA_STORAGE="${NAMA_STORAGE:-$(printf %s "$NAMA_HOST" | tr -cd 'a-z0-9')func}"
  NAMA_COSMOS="${NAMA_COSMOS:-${NAMA_HOST}-cosmos}"
  NAMA_FUNC="${NAMA_FUNC:-${NAMA_HOST}-func}"
  FQDN="${DNS_LABEL}.${LOKASI}.cloudapp.azure.com"
}

wajib() {
  local v
  for v in "$@"; do
    [ -n "${!v:-}" ] || galat "Parameter $v kosong di $BERKAS_PARAMETER"
  done
}

validasi_umum() {
  wajib RESOURCE_GROUP LOKASI NAMA_PREFIKS PEMILIK
  [[ "$NAMA_PREFIKS" =~ ^[A-Za-z][A-Za-z0-9-]{1,38}[A-Za-z0-9]$ ]] \
    || galat "NAMA_PREFIKS: huruf/angka/strip, 3-40 karakter, mulai huruf, akhiri huruf/angka."
  [[ "$DNS_LABEL" =~ ^[a-z][a-z0-9-]{1,61}[a-z0-9]$ ]] \
    || galat "DNS_LABEL harus huruf kecil/angka/strip (bawaan: NAMA_PREFIKS dikecilkan), 3-63 karakter."
  [[ "$PEMILIK" =~ ^[A-Za-z0-9._@-]{1,60}$ ]] || galat "PEMILIK hanya boleh huruf, angka, . _ @ -"
}

ip_ke_int() {
  local IFS=.
  local -a o
  read -r -a o <<<"$1"
  echo $(((o[0] << 24) + (o[1] << 16) + (o[2] << 8) + o[3]))
}

# Salah satu jika dua CIDR IPv4 saling tumpang tindih.
cidr_tumpang_tindih() {
  local ia ib la lb l mask
  ia="$(ip_ke_int "${1%/*}")"
  ib="$(ip_ke_int "${2%/*}")"
  la="${1#*/}"
  lb="${2#*/}"
  l=$((la < lb ? la : lb))
  mask=$(((0xFFFFFFFF << (32 - l)) & 0xFFFFFFFF))
  [ $((ia & mask)) -eq $((ib & mask)) ]
}

ipv4_valid() {
  local ip="$1" o
  [[ "$ip" =~ ^([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})\.([0-9]{1,3})$ ]] || return 1
  for o in "${BASH_REMATCH[@]:1}"; do
    [ "$o" -le 255 ] || return 1
  done
}

# ---- Fungsi yang memanggil az (hanya dipanggil dari skrip langkah, tidak dari rencana.sh) -----

pilih_langganan() {
  if [ -n "${LANGGANAN:-}" ]; then
    az account set --subscription "$LANGGANAN"
  fi
  local nama id
  nama="$(az account show --query name -o tsv)"
  id="$(az account show --query id -o tsv)"
  log "Langganan aktif: $nama ($id)"
  ID_LANGGANAN="$id"
}

# RG bersama harus sudah ada. Skrip ini tidak membuat atau menghapus RG.
pastikan_rg_ada() {
  local lokasi
  lokasi="$(az group show --name "$RESOURCE_GROUP" --query location -o tsv 2>/dev/null)" \
    || galat "Resource group '$RESOURCE_GROUP' tidak ditemukan atau tidak bisa dibaca. Skrip ini tidak membuat RG; minta asprak/pemilik langganan."
  log "RG ada: $RESOURCE_GROUP (lokasi $lokasi)"
}

huruf_kecil() { printf %s "$1" | tr '[:upper:]' '[:lower:]'; }

# Menolak mengubah resource bernama sama yang bukan milik CekDulu (RG ini dipakai kelompok lain).
# Nama resource Azure tidak peka huruf besar-kecil, jadi dibandingkan dalam huruf kecil.
# Pakai: pastikan_boleh_ubah <tipe resource> <nama>
pastikan_boleh_ubah() {
  local tipe="$1" nama daftar n t
  nama="$(huruf_kecil "$2")"
  daftar="$(az resource list -g "$RESOURCE_GROUP" --resource-type "$tipe" \
    --query "[].[name, tags.$TAG_PROYEK]" -o tsv)"
  while IFS=$'\t' read -r n t; do
    [ -n "$n" ] || continue
    if [ "$(huruf_kecil "$n")" = "$nama" ] && [ "$t" != "$NILAI_PROYEK" ]; then
      galat "$tipe '$n' sudah ada di $RESOURCE_GROUP dan BUKAN milik CekDulu (tag $TAG_PROYEK='$t'). Ganti NAMA_PREFIKS."
    fi
  done <<<"$daftar"
}

# Tag untuk semua resource. Pakai: az ... --tags "${TAGS[@]}"
siapkan_tag() {
  TAGS=("$TAG_PROYEK=$NILAI_PROYEK" "pemilik=$PEMILIK")
}
