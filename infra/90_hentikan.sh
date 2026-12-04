#!/usr/bin/env bash
# Menghentikan (deallocate) HANYA VM CekDulu agar tidak ditagih biaya komputasi.
# Disk OS dan IP publik statis tetap ditagih. Data PostgreSQL ada di disk, jadi tetap aman.
# VM dicari berdasarkan nama DAN tag proyek=cekdulu; VM kelompok lain di RG ini tidak disentuh.
# Menyalakan lagi: az vm start -g <RESOURCE_GROUP> -n <NAMA_PREFIKS>. Container pulih sendiri
# (restart: unless-stopped).
# Resource Fase 7 (Function Flex Consumption, Cosmos serverless, Storage; infra/40_statistik.sh) TIDAK
# dihentikan di sini: ditagih per pemakaian dan tidak punya status "stop". Tanpa lalu lintas, biaya
# mendekati nol (docs/riset/azure-fase7.md). Untuk membuangnya sama sekali: 99_hapus_semua.sh.
set -euo pipefail
# shellcheck source=_umum.sh disable=SC1091
. "$(dirname "${BASH_SOURCE[0]}")/_umum.sh"

muat_parameter
validasi_umum
pilih_langganan
pastikan_rg_ada

TAG="$(az vm show -g "$RESOURCE_GROUP" -n "$NAMA_VM" --query "tags.$TAG_PROYEK" -o tsv 2>/dev/null || true)"
[ "$TAG" = "$NILAI_PROYEK" ] \
  || galat "VM '$NAMA_VM' tidak ada atau tidak bertag $TAG_PROYEK=$NILAI_PROYEK. Tidak ada yang dihentikan."

log "Deallocate VM $NAMA_VM"
az vm deallocate -g "$RESOURCE_GROUP" -n "$NAMA_VM"
az vm get-instance-view -g "$RESOURCE_GROUP" -n "$NAMA_VM" \
  --query "instanceView.statuses[?starts_with(code,'PowerState/')].displayStatus | [0]" -o tsv
log "Disk OS dan IP publik statis tetap ditagih sampai 99_hapus_semua.sh."
