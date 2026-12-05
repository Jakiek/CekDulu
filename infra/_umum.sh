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
# allow lain, dan aturan bawaan DenyAllInbound menolak sisanya. Port 22 TIDAK dibuka bawaan
# (keputusan pemilik, rancangan §3 "Pengelolaan VM tanpa port 22"); infra/15_ssh.sh membukanya
# sementara dengan prioritas ini, sumber satu IPv4 /32.
PRIORITAS_SSH=100
NAMA_ATURAN_SSH="allow-ssh-sementara"     # dibuat/dihapus 15_ssh.sh; satu-satunya aturan 22 yang sah
NAMA_ATURAN_SSH_LAMA="allow-ssh-pemilik"  # aturan bawaan versi lama 10_jaringan.sh; dihapus 15_ssh.sh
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
# ---- Azure Run Command (pengelolaan VM tanpa SSH) --------------------------------------------------
# API managed Run Command: versi yang dipakai `az vm run-command create` di azure-cli 2.93.0
# (aaz/latest/vm/run_command/_create.py, api-version 2024-11-01). Cara kerja: Microsoft Learn,
# "Run scripts in a Linux VM in Azure using managed Run Commands" (dibaca 4 Des 2026): parameter
# bernama menjadi variabel lingkungan skrip, skrip berjalan sebagai root, output/error instanceView
# dibatasi 4 KB terakhir. Bahwa protectedParameters tidak dikembalikan saat run command dibaca dan
# tidak tercatat di Activity Log: (terverifikasi dengan uji canary 4 Des 2026, `docs/riset/run-command.md`).
API_RUN_COMMAND="2024-11-01"
RC_PREFIKS_NAMA="cekdulu-rc"           # nama run command: cekdulu-rc-<label>-<epoch>-<pid>; dihapus setelah selesai
RC_JEDA_DETIK="${RC_JEDA_DETIK:-10}"   # jeda polling; sama dengan jeda loop /healthz di 30_deploy.sh
# [placeholder: waktu tunggu tambahan di atas batas skrip untuk antrean agen VM; ukur setelah deploy pertama]
RC_TAMBAHAN_TUNGGU_DETIK="${RC_TAMBAHAN_TUNGGU_DETIK:-180}"
# Batas waktu skrip (timeoutInSeconds). Deploy: panduan-deploy.md Langkah 6 menyebut build image di VM
# "±10-15 menit"; 1800 dtk = 2x batas atasnya. Admin: satu `docker compose exec`.
# [placeholder: kedua batas ini belum diukur; sesuaikan setelah deploy pertama lewat Run Command]
RC_BATAS_DEPLOY_DETIK="${RC_BATAS_DEPLOY_DETIK:-1800}"   # bisa ditimpa lewat lingkungan (dipakai test)
RC_BATAS_ADMIN_DETIK="${RC_BATAS_ADMIN_DETIK:-300}"
# .env.produksi dikirim sebagai satu protected parameter (base64). Batas dari brief tugas ("kecil,
# <4 KB"). [placeholder: batas ukuran parameter Run Command dari dokumentasi Azure]
RC_BATAS_RAHASIA_BYTE=4096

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

# Satu alamat IPv4 publik yang layak jadi sumber aturan NSG: empat oktet desimal tanpa nol di depan
# (hindari tafsir oktal), dan di luar rentang khusus: 0/8, 10/8, 100.64/10 (CGNAT), 127/8,
# 169.254/16, 172.16/12, 192.168/16, dan 224.0.0.0 ke atas (multicast/cadangan, termasuk broadcast).
# Sumber rentang: RFC 1122, 1918, 3927, 6598 (daftar rentang IPv4 khusus IANA).
ipv4_publik() {
  local ip="$1" a b o
  [[ "$ip" =~ ^(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})$ ]] || return 1
  for o in "${BASH_REMATCH[@]:1}"; do
    [ "$o" -le 255 ] || return 1
  done
  a="${BASH_REMATCH[1]}"
  b="${BASH_REMATCH[2]}"
  [ "$a" -ne 0 ] && [ "$a" -ne 10 ] && [ "$a" -ne 127 ] && [ "$a" -lt 224 ] || return 1
  { [ "$a" -eq 100 ] && [ "$b" -ge 64 ] && [ "$b" -le 127 ]; } && return 1
  { [ "$a" -eq 169 ] && [ "$b" -eq 254 ]; } && return 1
  { [ "$a" -eq 172 ] && [ "$b" -ge 16 ] && [ "$b" -le 31 ]; } && return 1
  { [ "$a" -eq 192 ] && [ "$b" -eq 168 ]; } && return 1
  return 0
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

# Aturan NSG milik kita (NAMA_NSG). Dipakai 10_jaringan.sh (migrasi aturan SSH lama) dan 15_ssh.sh.
ada_aturan_nsg() { az network nsg rule show -g "$RESOURCE_GROUP" --nsg-name "$NAMA_NSG" -n "$1" -o none 2>/dev/null; }

hapus_aturan_nsg() {
  if ada_aturan_nsg "$1"; then
    log "Menghapus aturan NSG $1"
    az network nsg rule delete -g "$RESOURCE_GROUP" --nsg-name "$NAMA_NSG" -n "$1" -o none
  fi
}

# Tag untuk semua resource. Pakai: az ... --tags "${TAGS[@]}"
siapkan_tag() {
  TAGS=("$TAG_PROYEK=$NILAI_PROYEK" "pemilik=$PEMILIK")
}

# ---- Run Command (dipakai 30_deploy.sh dan 35_admin.sh) ----------------------------------------------
# Rahasia TIDAK pernah masuk argv `az`, `--scripts`/`--script`, atau riwayat shell: isinya ada di
# berkas sementara (direktori 0700, berkas 0600) dan dikirim sebagai protectedParameters lewat
# `az rest --body @berkas`. Soal log Azure (Activity Log, instance view):
# (terverifikasi dengan uji canary 4 Des 2026, `docs/riset/run-command.md`). Berkas dan run command dihapus di trap EXIT. Jangan jalankan skrip ini
# dengan `az --debug`: mode itu mencetak badan permintaan.

rc_siapkan() {
  command -v python3 >/dev/null 2>&1 || galat "python3 dibutuhkan untuk menyusun badan permintaan Run Command."
  RC_TMP="$(umask 077 && mktemp -d "${TMPDIR:-/tmp}/cekdulu-rc.XXXXXX")"
  RC_AKTIF=""
  trap rc_bersihkan EXIT
  trap 'exit 130' INT TERM
}

rc_bersihkan() {
  local kode=$?
  trap - EXIT
  if [ -n "${RC_AKTIF:-}" ]; then
    az vm run-command delete -g "$RESOURCE_GROUP" --vm-name "$NAMA_VM" -n "$RC_AKTIF" --yes -o none \
      || peringatan "Run command $RC_AKTIF belum terhapus. Hapus: az vm run-command delete -g $RESOURCE_GROUP --vm-name $NAMA_VM -n $RC_AKTIF --yes"
  fi
  [ -z "${RC_TMP:-}" ] || rm -rf "$RC_TMP"
  exit "$kode"
}

# Menolak VM yang bukan milik CekDulu (RG dipakai bersama), memastikan VM menyala, dan mengisi LOKASI_VM.
rc_pastikan_vm() {
  local tag status
  tag="$(az vm show -g "$RESOURCE_GROUP" -n "$NAMA_VM" --query "tags.$TAG_PROYEK" -o tsv 2>/dev/null || true)"
  [ "$tag" = "$NILAI_PROYEK" ] \
    || galat "VM '$NAMA_VM' tidak ada atau tidak bertag $TAG_PROYEK=$NILAI_PROYEK. Jalankan infra/20_vm.sh dulu."
  LOKASI_VM="$(az vm show -g "$RESOURCE_GROUP" -n "$NAMA_VM" --query location -o tsv)"
  [ -n "$LOKASI_VM" ] || galat "Lokasi VM $NAMA_VM tidak terbaca."
  status="$(az vm get-instance-view -g "$RESOURCE_GROUP" -n "$NAMA_VM" \
    --query "instanceView.statuses[?starts_with(code,'PowerState/')].code | [0]" -o tsv 2>/dev/null || true)"
  [ "$status" = "PowerState/running" ] \
    || galat "VM $NAMA_VM tidak berjalan (status: ${status:-tidak terbaca}). Nyalakan: az vm start -g $RESOURCE_GROUP -n $NAMA_VM"
}

# Menyusun badan JSON ke stdout. Argumen: <berkas skrip> <batas detik> <spesifikasi>...
#   publik:NAMA=NILAI       parameter biasa (tampil di Azure; jangan untuk rahasia)
#   rahasia64:NAMA=BERKAS   protected parameter; nilainya isi BERKAS dalam base64 (aman sebagai
#                           variabel lingkungan; yang ada di argv hanya jalur berkas, bukan isinya)
rc_buat_body() {
  python3 -I - "$LOKASI_VM" "$@" <<'PY'
import base64
import json
import sys

lokasi, skrip, batas, *spesifikasi = sys.argv[1:]
publik, rahasia = [], []
for butir in spesifikasi:
    jenis, _, sisa = butir.partition(":")
    nama, _, nilai = sisa.partition("=")
    if not nama.replace("_", "").isalnum() or nama[0].isdigit():
        sys.exit("nama parameter tidak valid")
    if jenis == "publik":
        publik.append({"name": nama, "value": nilai})
    elif jenis == "rahasia64":
        with open(nilai, "rb") as f:
            rahasia.append({"name": nama, "value": base64.b64encode(f.read()).decode("ascii")})
    else:
        sys.exit("jenis parameter tidak dikenal")
with open(skrip, encoding="utf-8") as f:
    teks = f.read()
badan = {
    "location": lokasi,
    "properties": {
        "source": {"script": teks},
        "parameters": publik,
        "protectedParameters": rahasia,
        "timeoutInSeconds": int(batas),
        "asyncExecution": False,
    },
}
json.dump(badan, sys.stdout)
PY
}

# Membaca status run command dari JSON `az rest --method get ...?$expand=instanceView`
# (properties.provisioningState dan properties.instanceView). `az vm run-command show --instance-view`
# TIDAK dipakai: di azure-cli 2.93 ia mengembalikan instanceView null untuk Run Command terkelola.
# Mencetak "<executionState> <exitCode>" dan menulis output/error ke berkas. Jika instanceView belum
# ada tetapi provisioningState=Failed, keadaannya "Failed". Argumen: <json> <out> <err>
rc_baca_status() {
  python3 -I - "$1" "$2" "$3" <<'PY'
import json
import sys

jalur, keluar, galat = sys.argv[1:]
try:
    with open(jalur, encoding="utf-8") as f:
        data = json.loads(f.read(), strict=False)  # output bisa memuat karakter kontrol mentah
except (OSError, ValueError):
    data = {}
if not isinstance(data, dict):
    data = {}
sifat = data.get("properties") or {}
tampilan = sifat.get("instanceView") or {}
with open(keluar, "w", encoding="utf-8") as f:
    f.write(tampilan.get("output") or "")
with open(galat, "w", encoding="utf-8") as f:
    f.write(tampilan.get("error") or "")
kode = tampilan.get("exitCode")
keadaan = tampilan.get("executionState")
if not keadaan:
    keadaan = "Failed" if sifat.get("provisioningState") == "Failed" else "-"
print(keadaan, "-" if kode is None else kode)
PY
}

# Menjalankan satu skrip di VM sebagai root lewat managed Run Command, menunggu selesai, menampilkan
# keluaran, lalu menghapus run command. Gagal (galat) jika executionState bukan Succeeded, exitCode
# bukan 0, atau baris penanda sukses tidak ada. `az vm run-command invoke` tidak dipakai: ia
# melaporkan sukses walau skrip gagal dan menaruh isi skrip di riwayat.
# Pakai: rc_jalankan <label huruf kecil> <berkas skrip> <batas detik> <penanda sukses> [spesifikasi...]
rc_jalankan() {
  local label="$1" skrip="$2" batas="$3" penanda="$4" nama url status keadaan kode i maks
  shift 4
  [[ "$label" =~ ^[a-z]{1,12}$ ]] || galat "label run command tidak valid: $label"
  nama="${RC_PREFIKS_NAMA}-${label}-$(date +%s)-$$"
  url="/subscriptions/$ID_LANGGANAN/resourceGroups/$RESOURCE_GROUP/providers/Microsoft.Compute/virtualMachines/$NAMA_VM/runCommands/$nama?api-version=$API_RUN_COMMAND"
  url_status="$url&\$expand=instanceView"   # versi API sama dengan PUT

  (umask 077 && rc_buat_body "$skrip" "$batas" "$@" >"$RC_TMP/body.json") \
    || galat "Gagal menyusun badan permintaan Run Command."
  log "Mengirim run command $nama ke VM $NAMA_VM (batas skrip $batas dtk)"
  # RC_AKTIF baru diisi setelah PUT sukses: bila ditolak (mis. 403), tidak ada yang perlu dihapus.
  az rest --method put --url "$url" --body "@$RC_TMP/body.json" -o none \
    || galat "Run command ditolak. Pastikan perannya punya izin Microsoft.Compute/virtualMachines/runCommands/write di $RESOURCE_GROUP dan agen VM sehat (az vm get-instance-view)."
  RC_AKTIF="$nama"
  rm -f "$RC_TMP/body.json"

  maks=$(((batas + RC_TAMBAHAN_TUNGGU_DETIK) / RC_JEDA_DETIK + 1))
  status=""
  keadaan=""
  for i in $(seq 1 "$maks"); do
    az rest --method get --url "$url_status" -o json >"$RC_TMP/status.json" 2>/dev/null || true
    status="$(rc_baca_status "$RC_TMP/status.json" "$RC_TMP/out.txt" "$RC_TMP/err.txt")"
    keadaan="${status%% *}"
    case "$keadaan" in
      Succeeded | Failed | TimedOut | Canceled) break ;;
    esac
    [ "$i" -lt "$maks" ] || galat "Run command belum selesai setelah $((maks * RC_JEDA_DETIK)) dtk (status terakhir: $status). Periksa di portal: VM > Operations > Run command."
    sleep "$RC_JEDA_DETIK"
  done
  kode="${status##* }"

  if [ -s "$RC_TMP/out.txt" ]; then sed 's/^/  | /' "$RC_TMP/out.txt"; fi
  if [ -s "$RC_TMP/err.txt" ]; then sed 's/^/  ! /' "$RC_TMP/err.txt" >&2; fi
  if [ "$keadaan" != "Succeeded" ] || [ "$kode" != "0" ] || ! grep -qxF "$penanda" "$RC_TMP/out.txt"; then
    galat "Skrip di VM gagal (state=$keadaan, exitCode=$kode; keluaran di atas dibatasi 4 KB terakhir). Run command dihapus; untuk debug: infra/15_ssh.sh buka."
  fi

  az vm run-command delete -g "$RESOURCE_GROUP" --vm-name "$NAMA_VM" -n "$nama" --yes -o none \
    || peringatan "Run command $nama belum terhapus; dicoba lagi saat skrip berakhir."
  RC_AKTIF=""
}
