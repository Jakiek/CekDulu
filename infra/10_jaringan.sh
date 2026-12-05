#!/usr/bin/env bash
# Langkah 1: jaringan. VNet 10.20.0.0/16, subnet snet-app 10.20.1.0/24, NSG.
# Tidak membuat RG (RG bersama harus sudah ada). Idempotens: resource yang sudah ada milik
# CekDulu dilewati, aturan NSG ditimpa ke keadaan yang diinginkan.
#
# NSG dipasang di subnet di sini. Pemasangan di NIC dilakukan di 20_vm.sh, karena NIC baru ada
# di sana (dua lapis dengan aturan sama; lalu lintas harus lolos keduanya).
#
# Aturan masuk (rancangan §3), tanpa aturan allow lain:
#   110  HTTP 80/tcp  dari Internet   (HTTP-01/pengalihan ke HTTPS, dilayani Caddy)
#   120  HTTPS 443/tcp dari Internet
# Port 22 TIDAK dibuka bawaan: VM dikelola lewat Azure Run Command (30_deploy.sh, 35_admin.sh).
# Untuk debug, infra/15_ssh.sh membuka aturan allow-ssh-sementara (22 dari satu IPv4 /32) dan
# menutupnya lagi. Sisanya ditolak oleh aturan bawaan DenyAllInbound. UDP 443 (HTTP/3) sengaja
# tidak dibuka; Caddy dikonfigurasi hanya h1/h2.
set -euo pipefail
# shellcheck source=_umum.sh disable=SC1091
. "$(dirname "${BASH_SOURCE[0]}")/_umum.sh"

muat_parameter
validasi_umum
siapkan_tag
pilih_langganan
pastikan_rg_ada

# Address space tidak boleh tumpang tindih dengan VNet milik kelompok lain di RG yang sama.
log "Memeriksa tumpang tindih address space dengan VNet lain di $RESOURCE_GROUP"
# Hasil az disimpan dulu ke variabel supaya kegagalannya tertangkap `set -e`.
DAFTAR_VNET="$(az network vnet list -g "$RESOURCE_GROUP" --query "[].name" -o tsv)"
while read -r nama; do
  [ -n "$nama" ] || continue
  [ "$nama" = "$NAMA_VNET" ] && continue
  PREFIKS_LAIN="$(az network vnet show -g "$RESOURCE_GROUP" -n "$nama" \
    --query "addressSpace.addressPrefixes[]" -o tsv)"
  while read -r prefiks; do
    [ -n "$prefiks" ] || continue
    [[ "$prefiks" == *:* ]] && continue # IPv6 dilewati
    if cidr_tumpang_tindih "$VNET_CIDR" "$prefiks"; then
      galat "VNet '$nama' ($prefiks) tumpang tindih dengan $VNET_CIDR. Hentikan; pilih CIDR lain."
    fi
    log "  tidak bentrok: $nama $prefiks"
  done <<<"$PREFIKS_LAIN"
done <<<"$DAFTAR_VNET"

pastikan_boleh_ubah Microsoft.Network/networkSecurityGroups "$NAMA_NSG"
pastikan_boleh_ubah Microsoft.Network/virtualNetworks "$NAMA_VNET"

log "NSG $NAMA_NSG"
if ! az network nsg show -g "$RESOURCE_GROUP" -n "$NAMA_NSG" -o none 2>/dev/null; then
  az network nsg create -g "$RESOURCE_GROUP" -n "$NAMA_NSG" -l "$LOKASI" --tags "${TAGS[@]}" -o none
fi

# Migrasi: versi lama skrip ini membuat allow-ssh-pemilik (22 dari IP pemilik). Port 22 kini tertutup
# bawaan, jadi aturan itu dihapus otomatis (NSG sudah dipastikan bertag proyek=cekdulu di atas).
if ada_aturan_nsg "$NAMA_ATURAN_SSH_LAMA"; then
  log "Aturan SSH lama $NAMA_ATURAN_SSH_LAMA ditemukan; dihapus karena port 22 kini tertutup bawaan (buka sementara: infra/15_ssh.sh buka)"
  hapus_aturan_nsg "$NAMA_ATURAN_SSH_LAMA"
fi

buat_aturan() { # nama prioritas port sumber
  az network nsg rule create -g "$RESOURCE_GROUP" --nsg-name "$NAMA_NSG" -n "$1" \
    --priority "$2" --direction Inbound --access Allow --protocol Tcp \
    --source-address-prefixes "$4" --source-port-ranges '*' \
    --destination-address-prefixes '*' --destination-port-ranges "$3" -o none
}
buat_aturan allow-http "$PRIORITAS_HTTP" 80 Internet
buat_aturan allow-https "$PRIORITAS_HTTPS" 443 Internet

# Tolak jika ada aturan allow masuk lain (mis. ditambahkan tangan). Satu-satunya pengecualian:
# $NAMA_ATURAN_SSH, yang dikelola infra/15_ssh.sh (SSH sementara dari satu IP /32).
# Aturan lama $NAMA_ATURAN_SSH_LAMA dihapus lebih dulu (migrasi di atas), jadi tidak dikecualikan.
LAIN="$(az network nsg rule list -g "$RESOURCE_GROUP" --nsg-name "$NAMA_NSG" \
  --query "[?direction=='Inbound' && access=='Allow' && name!='$NAMA_ATURAN_SSH' && name!='allow-http' && name!='allow-https'].name" -o tsv)"
[ -z "$LAIN" ] || galat "NSG $NAMA_NSG punya aturan allow masuk di luar rencana: $LAIN. Hapus manual atau periksa."
# Aturan SSH sementara hanya sah jika sumbernya satu alamat /32 (bukan *, Internet, rentang, atau
# daftar sumber jamak). Aman bila sourceAddressPrefix null (aturan ber-sourceAddressPrefixes): `||`
# JMESPath tidak mengevaluasi ends_with() jika sisi kirinya sudah benar.
SSH_LONGGAR="$(az network nsg rule list -g "$RESOURCE_GROUP" --nsg-name "$NAMA_NSG" \
  --query "[?name=='$NAMA_ATURAN_SSH' && (sourceAddressPrefix==null || !ends_with(sourceAddressPrefix, '/32') || (sourceAddressPrefixes!=null && length(sourceAddressPrefixes) > \`0\`))].name" -o tsv)"
[ -z "$SSH_LONGGAR" ] || galat "Aturan $NAMA_ATURAN_SSH di $NAMA_NSG bukan /32 (terlalu longgar). Jalankan infra/15_ssh.sh tutup."

log "VNet $NAMA_VNET ($VNET_CIDR) dan subnet $NAMA_SUBNET ($SUBNET_CIDR)"
if ! az network vnet show -g "$RESOURCE_GROUP" -n "$NAMA_VNET" -o none 2>/dev/null; then
  az network vnet create -g "$RESOURCE_GROUP" -n "$NAMA_VNET" -l "$LOKASI" \
    --address-prefixes "$VNET_CIDR" --subnet-name "$NAMA_SUBNET" --subnet-prefixes "$SUBNET_CIDR" \
    --tags "${TAGS[@]}" -o none
fi
az network vnet subnet update -g "$RESOURCE_GROUP" --vnet-name "$NAMA_VNET" -n "$NAMA_SUBNET" \
  --network-security-group "$NAMA_NSG" -o none

log "Selesai. Ringkasan aturan NSG:"
az network nsg rule list -g "$RESOURCE_GROUP" --nsg-name "$NAMA_NSG" \
  --query "[].{nama:name, prioritas:priority, arah:direction, akses:access, port:destinationPortRange, sumber:sourceAddressPrefix}" -o table
log "Lanjut: infra/20_vm.sh"
