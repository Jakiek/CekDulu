#!/usr/bin/env bash
# Langkah 0 (OPSIONAL): budget alert. Pengawasan biaya langganan lab diurus asprak (keputusan
# pemilik 3 Des 2026), jadi skrip lain TIDAK mensyaratkan langkah ini. Jalankan hanya jika mau
# peringatan biaya sendiri. Penanda infra/.budget_ok hanya catatan bahwa budget sudah dipasang.
#
# Budget bulanan dengan notifikasi email pada 50%, 80%, dan 100% biaya AKTUAL.
# Dipasang lewat REST API Consumption/budgets (`az rest`), bukan `az consumption budget create`,
# karena hanya API ini yang jelas mendukung filter tag (`filter.tags`) dan daftar notifikasi.
#
# Dua cakupan (BUDGET_CAKUPAN di parameter.env):
#   rg         budget pada resource group (bawaan). RG ini DIPAKAI BERSAMA kelompok lain, jadi
#              tanpa filter, biaya mereka ikut terhitung. BUDGET_FILTER_TAG=1 (bawaan) hanya
#              menghitung resource bertag proyek=cekdulu.
#   langganan  budget pada seluruh langganan (butuh izin Cost Management yang lebih luas).
#
# Keterbatasan filter tag (jelaskan ke pemilik): tag baru terbaca di data biaya setelah resource
# bertag dibuat dan datanya masuk (bisa berjam-jam), dan hanya resource yang mendukung tag yang
# terhitung. Sebelum itu budget bisa terlihat nol. Biaya resource tanpa tag tidak terhitung.
#
# Jika izin menolak (peran "Praktikan" mungkin tidak boleh menulis Microsoft.Consumption/budgets),
# skrip mencetak instruksi portal dan berhenti dengan galat. Penanda .budget_ok TIDAK ditulis.
# Setelah membuat budget di portal, tegaskan dengan: infra/00_budget.sh --manual
set -euo pipefail
# shellcheck source=_umum.sh disable=SC1091
. "$(dirname "${BASH_SOURCE[0]}")/_umum.sh"

muat_parameter
validasi_umum
wajib BUDGET_EMAIL BUDGET_USD
[[ "$BUDGET_EMAIL" =~ ^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$ ]] || galat "BUDGET_EMAIL tidak valid."
[[ "$BUDGET_USD" =~ ^[0-9]+(\.[0-9]+)?$ ]] || galat "BUDGET_USD harus angka positif, mis. 10."
[[ "$BUDGET_NAMA" =~ ^[A-Za-z0-9_-]{1,60}$ ]] || galat "BUDGET_NAMA hanya huruf, angka, _ dan -."
case "$BUDGET_CAKUPAN" in rg | langganan) ;; *) galat "BUDGET_CAKUPAN harus rg atau langganan." ;; esac

pilih_langganan
pastikan_rg_ada

if [ "$BUDGET_CAKUPAN" = "rg" ]; then
  SCOPE="/subscriptions/$ID_LANGGANAN/resourceGroups/$RESOURCE_GROUP"
else
  SCOPE="/subscriptions/$ID_LANGGANAN"
fi

tulis_penanda() {
  {
    printf 'cara=%s\n' "$1"
    printf 'scope=%s\n' "$SCOPE"
    printf 'nama=%s\n' "$BUDGET_NAMA"
    printf 'nominal_bulanan=%s\n' "$BUDGET_USD"
    printf 'filter_tag=%s\n' "$BUDGET_FILTER_TAG"
    printf 'waktu=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  } >"$BERKAS_BUDGET_OK"
  log "Penanda ditulis: $BERKAS_BUDGET_OK"
}

if [ "${1:-}" = "--manual" ]; then
  cat <<TEKS
Mode manual: kamu menyatakan sudah membuat budget sendiri di portal Azure
(Cost Management > Budgets, cakupan: $SCOPE, bulanan, notifikasi 50%/80%/100% ke $BUDGET_EMAIL).
Penanda hanya ditulis jika kamu mengetik kalimat berikut persis.
TEKS
  printf 'Ketik "budget sudah dibuat": '
  read -r jawab
  [ "$jawab" = "budget sudah dibuat" ] || galat "Tidak dikonfirmasi; penanda tidak ditulis."
  tulis_penanda manual
  exit 0
fi

BERKAS_BODY="$(mktemp)"
trap 'rm -f "$BERKAS_BODY"' EXIT

MULAI="$(date -u +%Y-%m-01T00:00:00Z)"                  # syarat API: tanggal 1 bulan berjalan
AKHIR="$(($(date -u +%Y) + 1))-$(date -u +%m)-01T00:00:00Z"
FILTER=""
if [ "$BUDGET_FILTER_TAG" = "1" ]; then
  FILTER="\"filter\": {\"tags\": {\"name\": \"$TAG_PROYEK\", \"operator\": \"In\", \"values\": [\"$NILAI_PROYEK\"]}},"
fi

notifikasi() {
  printf '"Actual_GreaterThan_%s_Percent": {"enabled": true, "operator": "GreaterThan", "threshold": %s, "thresholdType": "Actual", "locale": "en-us", "contactEmails": ["%s"]}' \
    "$1" "$1" "$BUDGET_EMAIL"
}

cat >"$BERKAS_BODY" <<JSON
{
  "properties": {
    "category": "Cost",
    "amount": $BUDGET_USD,
    "timeGrain": "Monthly",
    "timePeriod": {"startDate": "$MULAI", "endDate": "$AKHIR"},
    $FILTER
    "notifications": {
      $(notifikasi 50),
      $(notifikasi 80),
      $(notifikasi 100)
    }
  }
}
JSON

URL="https://management.azure.com${SCOPE}/providers/Microsoft.Consumption/budgets/${BUDGET_NAMA}?api-version=${API_BUDGET}"
log "Membuat/memperbarui budget '$BUDGET_NAMA' di $SCOPE (USD $BUDGET_USD/bulan, filter tag: $BUDGET_FILTER_TAG)"

if ! KELUARAN="$(az rest --method put --url "$URL" --body "@$BERKAS_BODY" 2>&1)"; then
  printf '%s\n' "$KELUARAN" >&2
  cat >&2 <<TEKS

GALAT: budget tidak bisa dibuat lewat CLI (kemungkinan izin: peran "Praktikan" tidak boleh menulis
Microsoft.Consumption/budgets, atau jenis langganan tidak mendukung budget di cakupan ini).
Langkah ini opsional; skrip lain tetap bisa dijalankan. Jika tetap mau budget, pilihan:
  1. Minta asprak/pemilik langganan membuat budget (cakupan: $SCOPE).
  2. Buat sendiri di portal: Cost Management > Budgets > Add. Cakupan di atas, bulanan,
     nominal $BUDGET_USD, filter tag $TAG_PROYEK=$NILAI_PROYEK (jika diinginkan), notifikasi aktual
     50%/80%/100% ke $BUDGET_EMAIL. Lalu jalankan: infra/00_budget.sh --manual
Penanda infra/.budget_ok TIDAK ditulis.
TEKS
  exit 1
fi

# Verifikasi dengan membaca kembali: harus ada tiga notifikasi.
JUMLAH="$(az rest --method get --url "$URL" --query "properties.notifications | length(@)" -o tsv)"
[ "$JUMLAH" = "3" ] || galat "Budget terbaca kembali dengan $JUMLAH notifikasi (diharapkan 3); penanda tidak ditulis."
tulis_penanda rest-api
log "Budget terpasang."
