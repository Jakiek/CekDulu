#!/usr/bin/env bash
# Langkah 4 (OPSIONAL, Fase 7): statistik anonim. Storage Account, Cosmos DB for NoSQL (serverless),
# Azure Function (Flex Consumption, Python 3.12), deploy kode functions/, lalu menulis tiga baris
# STATISTIK_* ke .env.produksi lokal. Tidak membuat RG. Rancangan: docs/rancangan/CekDulu_Senpro.md;
# hasil riset (paket, harga, perintah): docs/riset/azure-fase7.md.
#
# Urutan (tiap resource dicek dulu dengan `show`, jadi aman diulang):
#   1. Storage Account (Standard_LRS, StorageV2, TLS 1.2, tanpa akses blob publik, HTTPS saja)
#   2. Cosmos DB serverless (Session, TLS 1.2) + database cekdulu + container events dan statistik
#      (partition key /tanggal; events ber-TTL 90 hari)
#   3. Function App Flex Consumption, tanpa Application Insights, HTTPS saja
#   4. Tag proyek/pemilik pada storage, cosmos, function app, DAN App Service plan Flex
#   5. App settings: COSMOS_ENDPOINT, COSMOS_KEY, COSMOS_DB
#   6. Deploy zip functions/ (remote build)
#   7. Ambil function key (host default), tulis STATISTIK_URL_EVENT/URL_BACA/KUNCI ke .env.produksi
#
# Tag dipasang SESUDAH create dengan `az tag update --operation Merge` (azure-cli 2.93 menolak --tags
# pada `az vm create`, dan nilai tag angka seperti NIU gagal di `--set tags.x=`; pola yang terbukti
# ada di 20_vm.sh). 99_hapus_semua.sh memfilter berdasarkan tag, jadi resource tanpa tag tidak ikut
# terhapus: jika pemasangan tag gagal, skrip berhenti dengan perintah manual.
#
# Rahasia: kunci Cosmos hanya dilewatkan lewat berkas sementara izin 600 (`--settings @berkas`),
# bukan argumen perintah (argumen terlihat di daftar proses). Kunci function ditulis ke .env.produksi
# lewat berkas sementara izin 600 lalu mv. Tidak ada yang dicetak ke layar atau log.
#
# Function (Flex Consumption) ditagih per pemakaian, jadi 90_hentikan.sh tidak menghentikannya.
set -euo pipefail
# shellcheck source=_umum.sh disable=SC1091
. "$(dirname "${BASH_SOURCE[0]}")/_umum.sh"

# Sumber folder kode dan berkas lokal; dapat ditimpa lewat lingkungan (dipakai test).
DIR_FUNCTIONS="${DIR_FUNCTIONS:-$DIR_INFRA/../functions}"
ENV_LOKAL="${ENV_PRODUKSI:-$DIR_INFRA/../.env.produksi}"
# Tunggu function key (host default key dibuat setelah host pertama berjalan, bisa beberapa saat
# setelah deploy). [placeholder: 12 x 10 detik adalah perkiraan, bukan angka dari dokumentasi]
PERCOBAAN_KUNCI="${PERCOBAAN_KUNCI:-12}"
JEDA_KUNCI="${JEDA_KUNCI:-10}"

muat_parameter
validasi_umum
siapkan_tag

validasi_nama_statistik() {
  [[ "$NAMA_STORAGE" =~ ^[a-z0-9]{3,24}$ ]] \
    || galat "NAMA_STORAGE '$NAMA_STORAGE' harus 3-24 huruf kecil/angka (tanpa strip). Turunan dari NAMA_PREFIKS terlalu panjang? Isi NAMA_STORAGE di $BERKAS_PARAMETER."
  [[ "$NAMA_COSMOS" =~ ^[a-z0-9][a-z0-9-]{1,42}[a-z0-9]$ ]] \
    || galat "NAMA_COSMOS '$NAMA_COSMOS' harus 3-44 huruf kecil/angka/strip. Isi NAMA_COSMOS di $BERKAS_PARAMETER."
  [[ "$NAMA_FUNC" =~ ^[a-z0-9][a-z0-9-]{0,58}[a-z0-9]$ ]] \
    || galat "NAMA_FUNC '$NAMA_FUNC' harus 2-60 huruf kecil/angka/strip. Isi NAMA_FUNC di $BERKAS_PARAMETER."
}
validasi_nama_statistik
[[ "$PERCOBAAN_KUNCI" =~ ^[0-9]+$ && "$JEDA_KUNCI" =~ ^[0-9]+$ ]] \
  || galat "PERCOBAAN_KUNCI dan JEDA_KUNCI harus angka."

# Prasyarat lokal: diperiksa sebelum menyentuh Azure.
[ -f "$DIR_FUNCTIONS/function_app.py" ] && [ -f "$DIR_FUNCTIONS/requirements.txt" ] \
  || galat "Folder functions/ belum lengkap: $DIR_FUNCTIONS harus memuat function_app.py dan requirements.txt."
for r in "$RUTE_EVENT" "$RUTE_BACA"; do
  grep -q "route=\"$r\"" "$DIR_FUNCTIONS/function_app.py" \
    || galat "Route '$r' tidak ditemukan di function_app.py. Sesuaikan RUTE_EVENT/RUTE_BACA di _umum.sh."
done
command -v python3 >/dev/null 2>&1 || galat "python3 dibutuhkan untuk membuat zip (stdlib zipfile)."
[ ! -L "$ENV_LOKAL" ] || galat "$ENV_LOKAL adalah symlink; tidak ditulis."
DIR_ENV="$(dirname "$ENV_LOKAL")"
[ -d "$DIR_ENV" ] && [ -w "$DIR_ENV" ] || galat "Folder $DIR_ENV tidak bisa ditulis."

# Berkas sementara (izin 600/700), selalu dibersihkan saat keluar, termasuk saat galat.
umask 077
TMP_DIR=""
ENV_TMP=""
bersihkan() {
  [ -z "$TMP_DIR" ] || rm -rf "$TMP_DIR"
  [ -z "$ENV_TMP" ] || rm -f "$ENV_TMP"
}
trap bersihkan EXIT
TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/cekdulu-func.XXXXXX")"

pilih_langganan
pastikan_rg_ada

pastikan_boleh_ubah Microsoft.Storage/storageAccounts "$NAMA_STORAGE"
pastikan_boleh_ubah Microsoft.DocumentDB/databaseAccounts "$NAMA_COSMOS"
pastikan_boleh_ubah Microsoft.Web/sites "$NAMA_FUNC"

# Pasang tag proyek/pemilik pada satu resource (ID). Pakai: pasang_tag <id> <keterangan>
pasang_tag() {
  [ -n "$1" ] && [ "$1" != "None" ] || galat "ID $2 tidak terbaca; resource mungkin ada tanpa tag. Periksa dengan az ... show, lalu pasang tag manual."
  az tag update --resource-id "$1" --operation Merge --tags "${TAGS[@]}" -o none \
    || galat "Gagal memasang tag pada $2. Resource ada tetapi belum bertag. Pasang manual: az tag update --resource-id $1 --operation Merge --tags ${TAGS[*]}"
}

# ---- 1. Storage Account ---------------------------------------------------------------------------
log "Storage $NAMA_STORAGE (Standard_LRS, StorageV2, TLS 1.2, tanpa akses blob publik, HTTPS saja)"
if ! az storage account show -g "$RESOURCE_GROUP" -n "$NAMA_STORAGE" -o none 2>/dev/null; then
  az storage account create -g "$RESOURCE_GROUP" -n "$NAMA_STORAGE" -l "$LOKASI" \
    --sku Standard_LRS --kind StorageV2 --min-tls-version TLS1_2 \
    --allow-blob-public-access false --https-only true -o none
fi
pasang_tag "$(az storage account show -g "$RESOURCE_GROUP" -n "$NAMA_STORAGE" --query id -o tsv)" "Storage $NAMA_STORAGE"

# ---- 2. Cosmos DB (serverless) --------------------------------------------------------------------
log "Cosmos DB $NAMA_COSMOS (serverless, Session, TLS 1.2, $LOKASI); pembuatan akun bisa beberapa menit"
if ! az cosmosdb show -g "$RESOURCE_GROUP" -n "$NAMA_COSMOS" -o none 2>/dev/null; then
  # Serverless: satu region, tanpa throughput di container (tidak ada --throughput di bawah).
  az cosmosdb create -g "$RESOURCE_GROUP" -n "$NAMA_COSMOS" \
    --capabilities EnableServerless \
    --locations regionName="$LOKASI" failoverPriority=0 isZoneRedundant=False \
    --default-consistency-level Session --minimal-tls-version Tls12 -o none
fi
pasang_tag "$(az cosmosdb show -g "$RESOURCE_GROUP" -n "$NAMA_COSMOS" --query id -o tsv)" "Cosmos DB $NAMA_COSMOS"

log "Database $NAMA_DB_COSMOS, container $WADAH_EVENTS (TTL $TTL_EVENTS_DETIK detik) dan $WADAH_STATISTIK, kunci partisi $KUNCI_PARTISI"
if ! az cosmosdb sql database show -g "$RESOURCE_GROUP" -a "$NAMA_COSMOS" -n "$NAMA_DB_COSMOS" -o none 2>/dev/null; then
  az cosmosdb sql database create -g "$RESOURCE_GROUP" -a "$NAMA_COSMOS" -n "$NAMA_DB_COSMOS" -o none
fi
if ! az cosmosdb sql container show -g "$RESOURCE_GROUP" -a "$NAMA_COSMOS" -d "$NAMA_DB_COSMOS" -n "$WADAH_EVENTS" -o none 2>/dev/null; then
  az cosmosdb sql container create -g "$RESOURCE_GROUP" -a "$NAMA_COSMOS" -d "$NAMA_DB_COSMOS" -n "$WADAH_EVENTS" \
    --partition-key-path "$KUNCI_PARTISI" --ttl "$TTL_EVENTS_DETIK" -o none
fi
if ! az cosmosdb sql container show -g "$RESOURCE_GROUP" -a "$NAMA_COSMOS" -d "$NAMA_DB_COSMOS" -n "$WADAH_STATISTIK" -o none 2>/dev/null; then
  az cosmosdb sql container create -g "$RESOURCE_GROUP" -a "$NAMA_COSMOS" -d "$NAMA_DB_COSMOS" -n "$WADAH_STATISTIK" \
    --partition-key-path "$KUNCI_PARTISI" -o none
fi

# ---- 3. Function App (Flex Consumption) -----------------------------------------------------------
log "Function App $NAMA_FUNC (Flex Consumption, $RUNTIME_FUNC $VERSI_RUNTIME_FUNC, tanpa Application Insights)"
if ! az functionapp show -g "$RESOURCE_GROUP" -n "$NAMA_FUNC" -o none 2>/dev/null; then
  # Hanya informasi: Flex di region ini terdaftar di dokumentasi, tetapi kebijakan langganan bisa membatasi.
  LOKASI_FLEX="$(az functionapp list-flexconsumption-locations --query "[].name" -o tsv 2>/dev/null || true)"
  LOKASI_FLEX_NORM="$(printf '%s\n' "$LOKASI_FLEX" | tr -d ' ' | tr '[:upper:]' '[:lower:]')"
  case $'\n'"$LOKASI_FLEX_NORM"$'\n' in
    *$'\n'"$LOKASI"$'\n'*) ;;
    *) peringatan "Tidak bisa memastikan Flex Consumption tersedia di $LOKASI (daftar: ${LOKASI_FLEX:-kosong}). Lanjut; create akan gagal jika memang tidak ada." ;;
  esac
  az functionapp create -g "$RESOURCE_GROUP" -n "$NAMA_FUNC" --storage-account "$NAMA_STORAGE" \
    --flexconsumption-location "$LOKASI" --runtime "$RUNTIME_FUNC" --runtime-version "$VERSI_RUNTIME_FUNC" \
    --disable-app-insights true --https-only true -o none
fi
pasang_tag "$(az functionapp show -g "$RESOURCE_GROUP" -n "$NAMA_FUNC" --query id -o tsv)" "Function App $NAMA_FUNC"
# Plan Flex dibuat otomatis oleh `functionapp create`; ambil dari function app dan beri tag juga.
pasang_tag "$(az functionapp show -g "$RESOURCE_GROUP" -n "$NAMA_FUNC" --query appServicePlanId -o tsv)" "App Service plan Flex milik $NAMA_FUNC"
# Pastikan HTTPS saja walau function app sudah ada sebelumnya.
if [ "$(az functionapp show -g "$RESOURCE_GROUP" -n "$NAMA_FUNC" --query httpsOnly -o tsv)" != "true" ]; then
  az functionapp update -g "$RESOURCE_GROUP" -n "$NAMA_FUNC" --set httpsOnly=true -o none
fi

# ---- 4. App settings (rahasia lewat berkas sementara, bukan argumen) ------------------------------
log "App settings: COSMOS_ENDPOINT, COSMOS_KEY, COSMOS_DB"
ENDPOINT_COSMOS="$(az cosmosdb show -g "$RESOURCE_GROUP" -n "$NAMA_COSMOS" --query documentEndpoint -o tsv)"
[[ "$ENDPOINT_COSMOS" =~ ^https://[A-Za-z0-9.:/_-]+$ ]] || galat "Endpoint Cosmos tidak terbaca atau tidak berbentuk https://..."
KUNCI_COSMOS="$(az cosmosdb keys list -g "$RESOURCE_GROUP" -n "$NAMA_COSMOS" --type keys --query primaryMasterKey -o tsv)"
[[ "$KUNCI_COSMOS" =~ ^[A-Za-z0-9+/=]+$ ]] || galat "Kunci Cosmos tidak terbaca (bukan base64)."
BERKAS_SETELAN="$TMP_DIR/setelan.json"
printf '{"COSMOS_ENDPOINT":"%s","COSMOS_KEY":"%s","COSMOS_DB":"%s"}\n' \
  "$ENDPOINT_COSMOS" "$KUNCI_COSMOS" "$NAMA_DB_COSMOS" >"$BERKAS_SETELAN"
KUNCI_COSMOS=""
az functionapp config appsettings set -g "$RESOURCE_GROUP" -n "$NAMA_FUNC" --settings "@$BERKAS_SETELAN" -o none
rm -f "$BERKAS_SETELAN"

# ---- 5. Deploy kode (zip, remote build) -----------------------------------------------------------
log "Membuat zip dari $DIR_FUNCTIONS (tanpa __pycache__, .venv, local.settings.json, .env*, tests)"
BERKAS_ZIP="$TMP_DIR/functions.zip"
python3 -I - "$DIR_FUNCTIONS" "$BERKAS_ZIP" <<'PY'
import os
import sys
import zipfile

akar, tujuan = sys.argv[1], sys.argv[2]
LEWATI_DIR = {"__pycache__", ".venv", "venv", ".python_packages", ".git", ".vscode", "tests", "test",
              ".pytest_cache", ".ruff_cache", ".mypy_cache"}
LEWATI_BERKAS = {"local.settings.json", ".DS_Store", "README.md"}
with zipfile.ZipFile(tujuan, "w", zipfile.ZIP_DEFLATED) as z:
    for dasar, dirs, berkas in os.walk(akar):
        dirs[:] = sorted(d for d in dirs
                         if d not in LEWATI_DIR and not os.path.islink(os.path.join(dasar, d)))
        for nama in sorted(berkas):
            jalur = os.path.join(dasar, nama)
            if (nama in LEWATI_BERKAS or nama.startswith(".env") or nama.endswith((".pyc", ".pyo"))
                    or os.path.islink(jalur)):
                continue
            z.write(jalur, os.path.relpath(jalur, akar))
PY
log "Deploy ke $NAMA_FUNC (remote build; beberapa menit)"
az functionapp deployment source config-zip -g "$RESOURCE_GROUP" -n "$NAMA_FUNC" \
  --src "$BERKAS_ZIP" --build-remote true -o none

# ---- 6. Function key dan .env.produksi ------------------------------------------------------------
# Host default key berlaku untuk semua fungsi ber-auth_level FUNCTION (function_app.py memakai
# AuthLevel.FUNCTION di kedua route HTTP). Kunci master tidak dipakai.
log "Mengambil function key (host default)"
KUNCI_FUNC=""
percobaan=0
while :; do
  KUNCI_FUNC="$(az functionapp keys list -g "$RESOURCE_GROUP" -n "$NAMA_FUNC" --query functionKeys.default -o tsv 2>/dev/null || true)"
  case "$KUNCI_FUNC" in "" | None | null) KUNCI_FUNC="" ;; *) break ;; esac
  percobaan=$((percobaan + 1))
  [ "$percobaan" -lt "$PERCOBAAN_KUNCI" ] \
    || galat "Function key belum tersedia setelah $PERCOBAAN_KUNCI percobaan. Tunggu host menyala, lalu jalankan ulang infra/40_statistik.sh (aman diulang)."
  log "Function key belum ada (percobaan $percobaan/$PERCOBAAN_KUNCI); menunggu $JEDA_KUNCI detik"
  sleep "$JEDA_KUNCI"
done
[[ "$KUNCI_FUNC" =~ ^[A-Za-z0-9_+/=.-]+$ ]] || galat "Function key berisi karakter tak terduga; tidak ditulis ke $ENV_LOKAL."

HOST_FUNC="$(huruf_kecil "$(az functionapp show -g "$RESOURCE_GROUP" -n "$NAMA_FUNC" --query "properties.defaultHostName || defaultHostName" -o tsv)")"
[[ "$HOST_FUNC" =~ ^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$ ]] || galat "Nama host Function tidak terbaca: '$HOST_FUNC'"
URL_EVENT="https://$HOST_FUNC/api/$RUTE_EVENT"
URL_BACA="https://$HOST_FUNC/api/$RUTE_BACA"

# Ganti baris yang sudah ada di tempatnya (mempertahankan urutan dan semua baris lain), tambahkan
# yang belum ada di akhir. Ditulis ke berkas sementara izin 600 di folder yang sama, lalu mv.
# Nilai hanya lewat variabel dan printf bawaan shell, tidak pernah lewat argumen proses.
perbarui_env() { # $1 = berkas, sisanya KUNCI=NILAI
  local berkas="$1" tmp baris pasangan nama selesai="|" tulis buang
  shift
  tmp="$(mktemp "$DIR_ENV/.env.produksi.XXXXXX")"
  ENV_TMP="$tmp"
  {
    if [ -f "$berkas" ]; then
      while IFS= read -r baris || [ -n "$baris" ]; do
        tulis="$baris"
        buang=0
        for pasangan in "$@"; do
          nama="${pasangan%%=*}"
          case "$baris" in
            "$nama="*)
              case "$selesai" in
                *"|$nama|"*) buang=1 ;; # kunci yang sama muncul lagi: duplikat dibuang
                *)
                  tulis="$pasangan"
                  selesai="$selesai$nama|"
                  ;;
              esac
              ;;
          esac
        done
        [ "$buang" = "1" ] || printf '%s\n' "$tulis"
      done <"$berkas"
    fi
    for pasangan in "$@"; do
      nama="${pasangan%%=*}"
      case "$selesai" in *"|$nama|"*) ;; *) printf '%s\n' "$pasangan" ;; esac
    done
  } >"$tmp"
  chmod 600 "$tmp"
  mv -f "$tmp" "$berkas"
  ENV_TMP=""
}
log "Menulis STATISTIK_URL_EVENT, STATISTIK_URL_BACA, STATISTIK_KUNCI ke $ENV_LOKAL (izin 600)"
perbarui_env "$ENV_LOKAL" \
  "STATISTIK_URL_EVENT=$URL_EVENT" \
  "STATISTIK_URL_BACA=$URL_BACA" \
  "STATISTIK_KUNCI=$KUNCI_FUNC"
KUNCI_FUNC=""

log "Selesai. Event: $URL_EVENT ; baca: $URL_BACA (kunci hanya di $ENV_LOKAL)"
log "Aplikasi membaca nilai ini dari .env.produksi: jalankan infra/30_deploy.sh lagi agar VM menerimanya."
