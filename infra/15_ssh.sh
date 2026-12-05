#!/usr/bin/env bash
# Membuka dan menutup SSH (port 22) sementara untuk debug interaktif. Pakai:
#   infra/15_ssh.sh buka     buka 22 hanya dari IP publik IPv4 kamu saat ini (/32)
#   infra/15_ssh.sh tutup    hapus aturan SSH (juga aturan lama allow-ssh-pemilik)
#   infra/15_ssh.sh status   tampilkan aturan SSH yang ada
#
# Port 22 tertutup secara bawaan (keputusan pemilik, rancangan §3 "Pengelolaan VM tanpa port 22");
# deploy dan akun Admin lewat Azure Run Command (30_deploy.sh, 35_admin.sh), tanpa SSH. Skrip ini
# hanya untuk debug. SELALU jalankan `tutup` setelah selesai.
#
# Satu NSG (terpasang di subnet dan NIC) memegang aturannya. Sumber aturan hanya "<ipv4>/32":
# tidak pernah "*", 0.0.0.0/0, atau Internet. Aturan dibuat/dihapus hanya di NSG bertag
# proyek=cekdulu; resource kelompok lain di RG ini tidak disentuh.
set -euo pipefail
# shellcheck source=_umum.sh disable=SC1091
. "$(dirname "${BASH_SOURCE[0]}")/_umum.sh"

# Layanan pendeteksi IP publik IPv4 pemanggil (sumber: brief tugas). Batas waktu 10 dtk sama dengan
# ConnectTimeout SSH di 30_deploy.sh versi lama.
URL_IP_PUBLIK="https://api.ipify.org"
BATAS_DETIK_IP=10

AKSI="${1:-}"
[ "$#" -le 1 ] || galat "Terlalu banyak argumen. Pakai: infra/15_ssh.sh buka|tutup|status"
case "$AKSI" in
  buka | tutup | status) ;;
  *) galat "Pakai: infra/15_ssh.sh buka|tutup|status" ;;
esac

muat_parameter
wajib RESOURCE_GROUP LOKASI NAMA_PREFIKS
pilih_langganan
pastikan_rg_ada

TAG_NSG="$(az network nsg show -g "$RESOURCE_GROUP" -n "$NAMA_NSG" --query "tags.$TAG_PROYEK" -o tsv 2>/dev/null || true)"
[ "$TAG_NSG" = "$NILAI_PROYEK" ] \
  || galat "NSG '$NAMA_NSG' tidak ada atau tidak bertag $TAG_PROYEK=$NILAI_PROYEK. Jalankan infra/10_jaringan.sh dulu."

tampilkan() {
  local daftar
  daftar="$(az network nsg rule list -g "$RESOURCE_GROUP" --nsg-name "$NAMA_NSG" \
    --query "[?direction=='Inbound' && (destinationPortRange=='22' || name=='$NAMA_ATURAN_SSH' || name=='$NAMA_ATURAN_SSH_LAMA')].{nama:name, prioritas:priority, akses:access, port:destinationPortRange, sumber:sourceAddressPrefix}" \
    -o table)"
  if [ -n "$daftar" ]; then
    printf '%s\n' "$daftar"
  else
    log "Tidak ada aturan SSH: port 22 tertutup (ditolak DenyAllInbound)."
  fi
}

case "$AKSI" in
  buka)
    IP_SAAT_INI="$(curl -4 -fsS --max-time "$BATAS_DETIK_IP" "$URL_IP_PUBLIK" 2>/dev/null | tr -d '[:space:]' || true)"
    ipv4_publik "$IP_SAAT_INI" \
      || galat "Jawaban $URL_IP_PUBLIK bukan satu alamat IPv4 publik yang valid (ditolak: bukan IPv4, berawalan nol, atau rentang privat/loopback/link-local/CGNAT/multicast). Port 22 tetap tertutup."
    # Aturan lama memakai prioritas yang sama; prioritas harus unik di satu NSG.
    hapus_aturan_nsg "$NAMA_ATURAN_SSH_LAMA"
    log "Membuka 22/tcp dari $IP_SAAT_INI/32 (aturan $NAMA_ATURAN_SSH, prioritas $PRIORITAS_SSH)"
    az network nsg rule create -g "$RESOURCE_GROUP" --nsg-name "$NAMA_NSG" -n "$NAMA_ATURAN_SSH" \
      --priority "$PRIORITAS_SSH" --direction Inbound --access Allow --protocol Tcp \
      --source-address-prefixes "$IP_SAAT_INI/32" --source-port-ranges '*' \
      --destination-address-prefixes '*' --destination-port-ranges 22 -o none
    tampilkan
    log "Sambung: ssh -i <kunci privat> $USER_VM@$FQDN"
    peringatan "INGAT: jalankan 'infra/15_ssh.sh tutup' setelah selesai. Selama aturan ada, 22 terbuka untuk $IP_SAAT_INI/32."
    ;;
  tutup)
    hapus_aturan_nsg "$NAMA_ATURAN_SSH"
    hapus_aturan_nsg "$NAMA_ATURAN_SSH_LAMA"
    tampilkan
    ;;
  status)
    tampilkan
    ;;
esac
