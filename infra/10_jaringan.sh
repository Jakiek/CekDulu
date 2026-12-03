#!/usr/bin/env bash
# Langkah 1: jaringan. VNet 10.20.0.0/16, subnet snet-app 10.20.1.0/24, NSG.
# Tidak membuat RG (RG bersama harus sudah ada). Idempotens: resource yang sudah ada milik
# CekDulu dilewati, aturan NSG ditimpa ke keadaan yang diinginkan.
#
# NSG dipasang di subnet di sini. Pemasangan di NIC dilakukan di 20_vm.sh, karena NIC baru ada
# di sana (dua lapis dengan aturan sama; lalu lintas harus lolos keduanya).
#
# Aturan masuk (rancangan §3), tanpa aturan allow lain:
#   100  SSH 22/tcp   dari IP_PEMILIK/32
#   110  HTTP 80/tcp  dari Internet   (HTTP-01/pengalihan ke HTTPS, dilayani Caddy)
#   120  HTTPS 443/tcp dari Internet
# Sisanya ditolak oleh aturan bawaan DenyAllInbound. UDP 443 (HTTP/3) sengaja tidak dibuka;
# Caddy dikonfigurasi hanya h1/h2.
set -euo pipefail
# shellcheck source=_umum.sh disable=SC1091
. "$(dirname "${BASH_SOURCE[0]}")/_umum.sh"

muat_parameter
validasi_umum
wajib IP_PEMILIK
ipv4_valid "$IP_PEMILIK" || galat "IP_PEMILIK harus satu alamat IPv4 tanpa /xx, mis. 203.0.113.7"
[ "$IP_PEMILIK" != "0.0.0.0" ] || galat "IP_PEMILIK 0.0.0.0 akan membuka SSH ke semua orang."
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
      galat "VNet '$nama' ($prefiks) tumpang tindih dengan $VNET_CIDR. Hentikan; putuskan CIDR lain dengan orchestrator."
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

buat_aturan() { # nama prioritas port sumber
  az network nsg rule create -g "$RESOURCE_GROUP" --nsg-name "$NAMA_NSG" -n "$1" \
    --priority "$2" --direction Inbound --access Allow --protocol Tcp \
    --source-address-prefixes "$4" --source-port-ranges '*' \
    --destination-address-prefixes '*' --destination-port-ranges "$3" -o none
}
buat_aturan allow-ssh-pemilik "$PRIORITAS_SSH" 22 "$IP_PEMILIK/32"
buat_aturan allow-http "$PRIORITAS_HTTP" 80 Internet
buat_aturan allow-https "$PRIORITAS_HTTPS" 443 Internet

# Tolak jika ada aturan allow masuk lain (mis. ditambahkan tangan).
LAIN="$(az network nsg rule list -g "$RESOURCE_GROUP" --nsg-name "$NAMA_NSG" \
  --query "[?direction=='Inbound' && access=='Allow' && name!='allow-ssh-pemilik' && name!='allow-http' && name!='allow-https'].name" -o tsv)"
[ -z "$LAIN" ] || galat "NSG $NAMA_NSG punya aturan allow masuk di luar rencana: $LAIN. Hapus manual atau periksa."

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
