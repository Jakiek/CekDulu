#!/usr/bin/env bash
# Menghapus semua resource CekDulu. TIDAK menghapus resource group (RG bersama dengan kelompok
# lain; peran Praktikan pun tidak boleh).
#
# Sebuah resource dihapus hanya jika SEMUA benar (dicek di sisi klien, selain filter --tag server):
#   - tag proyek=cekdulu DAN tag pemilik=<PEMILIK>
#   - nama berawalan NAMA_PREFIKS (dibandingkan dalam huruf kecil)
# Resource yang lolos tag tetapi tidak berawalan prefiks tidak dihapus, hanya diperingatkan.
# Setiap perintah hapus memakai ID resource dari hasil filter itu, bukan pola nama.
# Daftar ditampilkan dulu, lalu harus mengetik NAMA_PREFIKS untuk melanjutkan.
# Urutan: VM -> NIC -> disk -> IP publik -> VNet -> NSG. (VNet sebelum NSG: NSG yang masih
# terpasang di subnet tidak bisa dihapus; menghapus VNet melepas asosiasinya.)
set -euo pipefail
# shellcheck source=_umum.sh disable=SC1091
. "$(dirname "${BASH_SOURCE[0]}")/_umum.sh"

muat_parameter
validasi_umum
pilih_langganan
pastikan_rg_ada

# Kolom: tipe, nama, id, tag proyek, tag pemilik. (Tag kosong dicetak "None" oleh az.)
DAFTAR="$(az resource list -g "$RESOURCE_GROUP" --tag "$TAG_PROYEK=$NILAI_PROYEK" \
  --query "[].[type, name, id, tags.$TAG_PROYEK, tags.pemilik]" -o tsv)"
if [ -z "$DAFTAR" ]; then
  log "Tidak ada resource bertag $TAG_PROYEK=$NILAI_PROYEK di $RESOURCE_GROUP."
  exit 0
fi

PREFIKS_KECIL="$(huruf_kecil "$NAMA_PREFIKS")"
ID_VM="" ID_NIC="" ID_DISK="" ID_IP="" ID_VNET="" ID_NSG=""
TAK_DIKENAL="" SALAH_PREFIKS="" JUMLAH=0
TAB="$(printf '\t')"
while IFS="$TAB" read -r tipe nama id kolom_a kolom_b; do
  [ -n "$id" ] || continue
  # Filter klien: tag harus persis cocok (jangan hanya percaya filter server).
  [ "$kolom_a" = "$NILAI_PROYEK" ] && [ "$kolom_b" = "$PEMILIK" ] || continue
  nama_kecil="$(huruf_kecil "$nama")"
  case "$nama_kecil" in
    "$PREFIKS_KECIL"*) ;;
    *)
      SALAH_PREFIKS="$SALAH_PREFIKS$tipe $nama\n"
      continue
      ;;
  esac
  jenis="$(huruf_kecil "$tipe")"
  case "$jenis" in
    microsoft.compute/virtualmachines) ID_VM="$ID_VM $id" ;;
    microsoft.network/networkinterfaces) ID_NIC="$ID_NIC $id" ;;
    microsoft.compute/disks) ID_DISK="$ID_DISK $id" ;;
    microsoft.network/publicipaddresses) ID_IP="$ID_IP $id" ;;
    microsoft.network/virtualnetworks) ID_VNET="$ID_VNET $id" ;;
    microsoft.network/networksecuritygroups) ID_NSG="$ID_NSG $id" ;;
    *)
      TAK_DIKENAL="$TAK_DIKENAL$tipe $nama\n"
      continue
      ;;
  esac
  JUMLAH=$((JUMLAH + 1))
  printf '  %-45s %s\n' "$tipe" "$nama"
done <<<"$DAFTAR"

if [ -n "$SALAH_PREFIKS" ]; then
  peringatan "Bertag $TAG_PROYEK=$NILAI_PROYEK pemilik=$PEMILIK tetapi nama tidak berawalan '$NAMA_PREFIKS' (TIDAK dihapus):"
  printf '  %b' "$SALAH_PREFIKS" >&2
fi
if [ -n "$TAK_DIKENAL" ]; then
  peringatan "Tipe tak dikenal skrip ini (TIDAK dihapus, hapus manual jika perlu):"
  printf '  %b' "$TAK_DIKENAL" >&2
fi

# Info saja: resource berawalan sama tanpa tag proyek=cekdulu tidak akan disentuh.
TANPA_TAG="$(az resource list -g "$RESOURCE_GROUP" \
  --query "[?starts_with(name,'$NAMA_PREFIKS') && tags.$TAG_PROYEK!='$NILAI_PROYEK'].name" -o tsv)"
if [ -n "$TANPA_TAG" ]; then
  peringatan "Resource berawalan '$NAMA_PREFIKS' tanpa tag $TAG_PROYEK=$NILAI_PROYEK (TIDAK dihapus):"
  printf '  %s\n' "$TANPA_TAG" >&2
fi

[ "$JUMLAH" -gt 0 ] || {
  log "Tidak ada resource yang memenuhi syarat dihapus."
  exit 0
}

printf '\n%d resource di atas (tag %s=%s, pemilik=%s) akan DIHAPUS PERMANEN dari %s.\n' \
  "$JUMLAH" "$TAG_PROYEK" "$NILAI_PROYEK" "$PEMILIK" "$RESOURCE_GROUP"
printf 'Data PostgreSQL ikut hilang. Resource group tidak dihapus.\n'
printf 'Ketik "%s" untuk melanjutkan: ' "$NAMA_PREFIKS"
read -r JAWAB
[ "$JAWAB" = "$NAMA_PREFIKS" ] || galat "Konfirmasi tidak cocok; tidak ada yang dihapus."

hapus() { # perintah az ... (tanpa --ids) lalu daftar ID
  local perintah="$1" id
  shift
  for id in "$@"; do
    if az resource show --ids "$id" -o none 2>/dev/null; then
      log "Hapus: $id"
      # shellcheck disable=SC2086  # $perintah sengaja dipecah menjadi kata-kata az
      az $perintah --ids "$id"
    else
      log "Sudah tidak ada: $id"
    fi
  done
}
# shellcheck disable=SC2086  # daftar ID tidak mengandung spasi
{
  [ -z "$ID_VM" ] || hapus "vm delete --yes" $ID_VM
  [ -z "$ID_NIC" ] || hapus "network nic delete" $ID_NIC
  [ -z "$ID_DISK" ] || hapus "disk delete --yes" $ID_DISK
  [ -z "$ID_IP" ] || hapus "network public-ip delete" $ID_IP
  [ -z "$ID_VNET" ] || hapus "network vnet delete" $ID_VNET
  [ -z "$ID_NSG" ] || hapus "network nsg delete" $ID_NSG
}
log "Selesai. RG $RESOURCE_GROUP tidak disentuh."
