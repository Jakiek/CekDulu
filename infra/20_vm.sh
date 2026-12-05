#!/usr/bin/env bash
# Langkah 2: IP publik statis (Standard) + label DNS, NIC (dengan NSG), dan VM Ubuntu 24.04 LTS.
# Login hanya dengan kunci SSH (password dimatikan); port 22 sendiri tertutup di NSG sampai 15_ssh.sh buka. Tanpa NSG lain di tingkat VM selain yang
# dipasang di NIC dari langkah 10. Tidak membuat RG.
#
# Idempotens: IP, NIC, dan VM yang sudah ada milik CekDulu dilewati. Cloud-init hanya berjalan
# pada boot pertama VM; mengubahnya setelah VM ada tidak berpengaruh (hapus VM lalu buat ulang).
set -euo pipefail
# shellcheck source=_umum.sh disable=SC1091
. "$(dirname "${BASH_SOURCE[0]}")/_umum.sh"

muat_parameter
validasi_umum
wajib UKURAN_VM KUNCI_SSH_PUBLIK
siapkan_tag

KUNCI_SSH_PUBLIK="${KUNCI_SSH_PUBLIK/#\~/$HOME}"
[ -f "$KUNCI_SSH_PUBLIK" ] || galat "Kunci publik SSH tidak ada: $KUNCI_SSH_PUBLIK"
grep -q '^ssh-\|^ecdsa-' "$KUNCI_SSH_PUBLIK" || galat "$KUNCI_SSH_PUBLIK bukan kunci publik SSH (jangan beri kunci privat)."
[[ "$UKURAN_DISK_GB" =~ ^[0-9]+$ ]] || galat "UKURAN_DISK_GB harus angka."
CLOUD_INIT="$DIR_INFRA/cloud-init.yaml"
[ -f "$CLOUD_INIT" ] || galat "Tidak ada $CLOUD_INIT"

pilih_langganan
pastikan_rg_ada
az network vnet subnet show -g "$RESOURCE_GROUP" --vnet-name "$NAMA_VNET" -n "$NAMA_SUBNET" -o none \
  || galat "VNet/subnet belum ada. Jalankan infra/10_jaringan.sh dulu."
az network nsg show -g "$RESOURCE_GROUP" -n "$NAMA_NSG" -o none \
  || galat "NSG belum ada. Jalankan infra/10_jaringan.sh dulu."

pastikan_boleh_ubah Microsoft.Network/publicIPAddresses "$NAMA_IP"
pastikan_boleh_ubah Microsoft.Network/networkInterfaces "$NAMA_NIC"
pastikan_boleh_ubah Microsoft.Compute/virtualMachines "$NAMA_VM"
# Disk diperiksa hanya jika VM belum ada. Jika VM sudah ada (mis. run sebelumnya terputus sebelum
# VM/disk diberi tag), disk diambil dari VM itu sendiri, bukan dari nama, lalu diberi tag di bawah.
ADA_VM=0
az vm show -g "$RESOURCE_GROUP" -n "$NAMA_VM" -o none 2>/dev/null && ADA_VM=1
[ "$ADA_VM" = "1" ] || pastikan_boleh_ubah Microsoft.Compute/disks "$NAMA_DISK"

log "IP publik $NAMA_IP (Standard, statis, label DNS $DNS_LABEL)"
if ! az network public-ip show -g "$RESOURCE_GROUP" -n "$NAMA_IP" -o none 2>/dev/null; then
  az network public-ip create -g "$RESOURCE_GROUP" -n "$NAMA_IP" -l "$LOKASI" \
    --sku Standard --allocation-method Static --version IPv4 --dns-name "$DNS_LABEL" \
    --tags "${TAGS[@]}" -o none
fi

log "NIC $NAMA_NIC (NSG $NAMA_NSG terpasang di NIC dan di subnet)"
if ! az network nic show -g "$RESOURCE_GROUP" -n "$NAMA_NIC" -o none 2>/dev/null; then
  az network nic create -g "$RESOURCE_GROUP" -n "$NAMA_NIC" -l "$LOKASI" \
    --vnet-name "$NAMA_VNET" --subnet "$NAMA_SUBNET" \
    --network-security-group "$NAMA_NSG" --public-ip-address "$NAMA_IP" \
    --tags "${TAGS[@]}" -o none
fi

log "VM $NAMA_VM ($UKURAN_VM, Ubuntu 24.04 LTS, disk $UKURAN_DISK_GB GB $SKU_DISK)"
if [ "$ADA_VM" = "0" ]; then
  # Tanpa --assign-identity: VM tidak punya managed identity, jadi endpoint metadata (169.254.169.254)
  # tidak bisa dipakai meminta token Azure. Dijaga tests/unit/test_infra.py.
  # Ukuran VM: sesuaikan dengan ukuran yang diizinkan langganan lab. Jika ditolak (SKU tidak
  # tersedia/kuota), lihat: az vm list-skus -l <lokasi> --size <awalan> -o table
  az vm create -g "$RESOURCE_GROUP" -n "$NAMA_VM" -l "$LOKASI" \
    --computer-name "$NAMA_HOST" \
    --image "$CITRA_VM" --size "$UKURAN_VM" \
    --admin-username "$USER_VM" --authentication-type ssh --ssh-key-values "$KUNCI_SSH_PUBLIK" \
    --nics "$NAMA_NIC" \
    --os-disk-name "$NAMA_DISK" --os-disk-size-gb "$UKURAN_DISK_GB" --storage-sku "$SKU_DISK" \
    --os-disk-delete-option Delete \
    --custom-data "$CLOUD_INIT" \
    -o none
fi

# Tag VM dan disk OS dipasang lewat `az tag update`, bukan `--tags` pada `az vm create`: di
# azure-cli 2.93 parser `vm create` menolak --tags ("unrecognized arguments"), dan `az vm update
# --set tags.x=...` gagal untuk nilai tag berupa angka (mis. NIU pemilik). Merge menjaga tag lain.
# Jika create sukses tetapi pemasangan tag gagal, skrip berhenti di sini dengan pesan jelas.
# Menjalankan ulang tidak cukup: pastikan_boleh_ubah menolak VM bernama sama yang belum bertag
# proyek, jadi pesan galat memberi perintah `az tag update` untuk dijalankan manual. 99_hapus_semua.sh
# memakai filter tag, sehingga VM tanpa tag tidak ikut terhapus sampai tag terpasang.
ID_VM="$(az vm show -g "$RESOURCE_GROUP" -n "$NAMA_VM" --query id -o tsv)"
[ -n "$ID_VM" ] || galat "ID VM $NAMA_VM tidak terbaca; VM mungkin ada tanpa tag. Periksa dengan az vm show, lalu pasang tag manual."
az tag update --resource-id "$ID_VM" --operation Merge --tags "${TAGS[@]}" -o none \
  || galat "Gagal memasang tag pada VM $NAMA_VM. VM ada tetapi belum bertag. Pasang manual: az tag update --resource-id $ID_VM --operation Merge --tags ${TAGS[*]}"

# Disk OS juga diberi tag (ID dari VM-nya), supaya 99_hapus_semua.sh (filter tag) menemukannya.
ID_DISK_OS="$(az vm show -g "$RESOURCE_GROUP" -n "$NAMA_VM" \
  --query "storageProfile.osDisk.managedDisk.id" -o tsv)"
[ -n "$ID_DISK_OS" ] || galat "Disk OS VM $NAMA_VM tidak terbaca."
az tag update --resource-id "$ID_DISK_OS" --operation Merge --tags "${TAGS[@]}" -o none \
  || galat "Gagal memasang tag pada disk OS. Pasang manual: az tag update --resource-id $ID_DISK_OS --operation Merge --tags ${TAGS[*]}"

IP="$(az network public-ip show -g "$RESOURCE_GROUP" -n "$NAMA_IP" --query ipAddress -o tsv)"
FQDN_AKTUAL="$(az network public-ip show -g "$RESOURCE_GROUP" -n "$NAMA_IP" --query dnsSettings.fqdn -o tsv)"
log "VM siap. IP publik: $IP, nama DNS: $FQDN_AKTUAL"
log "Cloud-init masih memasang Docker (beberapa menit). 30_deploy.sh menunggunya."
log "Isi DOMAIN=$FQDN_AKTUAL dan BASE_URL_PUBLIK=https://$FQDN_AKTUAL di .env.produksi."
