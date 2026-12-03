#!/usr/bin/env bash
# Langkah 3: deploy aplikasi ke VM lewat SSH. Tidak memanggil az (nama DNS dihitung dari parameter).
#
# 1. tunggu SSH dan cloud-init selesai (Docker terpasang)
# 2. git clone / pull repo publik ke ~/cekdulu di VM
# 3. salin .env.produksi lokal ke VM dengan izin 600 (tidak pernah lewat git)
# 4. docker compose --env-file .env.produksi -f deploy/compose.prod.yml up -d --build
# 5. tunggu https://<nama DNS>/healthz
#
# Prasyarat: infra/20_vm.sh sudah jalan, dan .env.produksi di akar repo sudah diisi
# (salin dari .env.produksi.example). Aman dijalankan ulang untuk memperbarui versi.
set -euo pipefail
# shellcheck source=_umum.sh disable=SC1091
. "$(dirname "${BASH_SOURCE[0]}")/_umum.sh"

muat_parameter
wajib LOKASI NAMA_PREFIKS KUNCI_SSH_PUBLIK REPO_URL REPO_BRANCH
KUNCI_SSH_PUBLIK="${KUNCI_SSH_PUBLIK/#\~/$HOME}"
KUNCI_PRIVAT="${KUNCI_SSH_PUBLIK%.pub}"
[ -f "$KUNCI_PRIVAT" ] || galat "Kunci privat tidak ada: $KUNCI_PRIVAT (harus se-path dengan kunci publik tanpa .pub)"
[[ "$REPO_URL" =~ ^https://[A-Za-z0-9./_-]+$ ]] || galat "REPO_URL harus https:// tanpa karakter khusus."
[[ "$REPO_BRANCH" =~ ^[A-Za-z0-9._/-]+$ ]] || galat "REPO_BRANCH mengandung karakter tak valid."

ENV_LOKAL="${ENV_PRODUKSI:-$DIR_INFRA/../.env.produksi}"
[ -f "$ENV_LOKAL" ] || galat "Berkas $ENV_LOKAL tidak ada. Salin dari .env.produksi.example dan isi."

nilai_env() { grep -E "^$1=" "$ENV_LOKAL" | head -n 1 | cut -d= -f2-; }
for k in POSTGRES_USER POSTGRES_DB POSTGRES_PASSWORD DOMAIN BASE_URL_PUBLIK KUNCI_SESI_ADMIN; do
  [ -n "$(nilai_env "$k")" ] || galat "$k kosong di $ENV_LOKAL"
done
[ "$(nilai_env DOMAIN)" = "$FQDN" ] \
  || galat "DOMAIN di .env.produksi harus $FQDN (DNS_LABEL.LOKASI.cloudapp.azure.com), bukan '$(nilai_env DOMAIN)'."
[ "$(nilai_env BASE_URL_PUBLIK)" = "https://$FQDN" ] || galat "BASE_URL_PUBLIK harus https://$FQDN"
[[ "$(nilai_env POSTGRES_PASSWORD)" =~ ^[A-Za-z0-9._~-]{16,}$ ]] \
  || galat "POSTGRES_PASSWORD harus >=16 karakter aman-URL (huruf/angka/._~-); buat dengan: openssl rand -hex 24"
[[ "$(nilai_env KUNCI_SESI_ADMIN)" =~ ^[A-Za-z0-9._~-]{32,}$ ]] \
  || galat "KUNCI_SESI_ADMIN minimal 32 karakter dari huruf/angka/._~- (secrets.token_urlsafe(48) memenuhi)."

SSH_OPSI=(-i "$KUNCI_PRIVAT" -o IdentitiesOnly=yes -o BatchMode=yes -o ConnectTimeout=10
  -o ServerAliveInterval=30 -o StrictHostKeyChecking=accept-new)
# shellcheck disable=SC2029  # argumen sengaja diperluas di sisi klien
ssh_vm() { ssh "${SSH_OPSI[@]}" "$USER_VM@$FQDN" "$@"; }
COMPOSE="docker compose --env-file .env.produksi -f deploy/compose.prod.yml"

log "Menunggu SSH ke $USER_VM@$FQDN"
for i in $(seq 1 30); do
  if ERR_SSH="$(ssh_vm true 2>&1)"; then
    break
  fi
  case "$ERR_SSH" in
    *"HOST IDENTIFICATION HAS CHANGED"*)
      galat "Kunci host SSH $FQDN berubah (biasa terjadi jika VM dibuat ulang dengan nama/IP yang sama). Jika itu memang VM baru kamu: ssh-keygen -R $FQDN, lalu jalankan ulang."
      ;;
  esac
  [ "$i" -lt 30 ] || galat "SSH tidak tersambung. Periksa IP_PEMILIK di NSG (IP kamu berubah?) dan status VM. Galat terakhir: $ERR_SSH"
  sleep 10
done

log "Menunggu cloud-init selesai (pemasangan Docker)"
STATUS_CI=0
ssh_vm 'sudo cloud-init status --wait' || STATUS_CI=$?
case "$STATUS_CI" in
  0) ;;
  2) peringatan "cloud-init selesai dengan status degraded (kode 2): ada galat yang bisa dipulihkan. Periksa: ssh ... 'sudo tail -80 /var/log/cloud-init-output.log'. Lanjut jika Docker terpasang." ;;
  *) galat "cloud-init gagal (kode $STATUS_CI). Baca: ssh ... 'sudo tail -80 /var/log/cloud-init-output.log'" ;;
esac
ssh_vm 'docker --version && docker compose version' || galat "Docker belum terpasang di VM."

log "Mengambil kode ($REPO_URL, cabang $REPO_BRANCH)"
ssh_vm bash -s -- "$REPO_URL" "$REPO_BRANCH" <<'REMOTE'
set -euo pipefail
url="$1"; cabang="$2"; dir="$HOME/cekdulu"
if [ -d "$dir/.git" ]; then
  git -C "$dir" fetch --prune origin "$cabang"
  git -C "$dir" checkout "$cabang"
  git -C "$dir" pull --ff-only origin "$cabang"
else
  git clone --branch "$cabang" "$url" "$dir"
fi
git -C "$dir" log -1 --format='commit %h %s'
# Cabang harus sudah memuat berkas deploy dan entrypoint baru (push dijalankan pemilik).
if ! test -f "$dir/deploy/compose.prod.yml" || ! grep -q -- --proxy-headers "$dir/docker/entrypoint.sh"; then
  echo "GALAT: cabang '$cabang' di $url belum memuat berkas deploy (deploy/compose.prod.yml dan --proxy-headers di docker/entrypoint.sh); push/merge dulu." >&2
  exit 1
fi
REMOTE

log "Menyalin .env.produksi (izin 600, umask 077 sejak dibuat)"
# shellcheck disable=SC2016  # $HOME harus diperluas di VM, bukan di sini
ssh_vm 'umask 077 && cat > "$HOME/cekdulu/.env.produksi" && chmod 600 "$HOME/cekdulu/.env.produksi"' <"$ENV_LOKAL"

log "docker compose up -d --build (lama pada build pertama)"
ssh_vm "cd \"\$HOME/cekdulu\" && $COMPOSE up -d --build && $COMPOSE ps"

log "Menunggu https://$FQDN/healthz (Caddy meminta sertifikat Let's Encrypt; bisa 1-2 menit)"
for i in $(seq 1 30); do
  JAWABAN="$(curl -fsS --max-time 10 "https://$FQDN/healthz" 2>/dev/null || true)"
  if [ "$JAWABAN" = '{"status":"ok"}' ]; then
    log "OK: https://$FQDN/healthz menjawab. Aplikasi: https://$FQDN/"
    cat <<TEKS

Membuat akun Admin (password lewat prompt, tidak masuk riwayat shell):
  ssh -t -i $KUNCI_PRIVAT $USER_VM@$FQDN \\
    'cd ~/cekdulu && $COMPOSE exec app python -m app.tugas.buat_admin --username <nama>'
Log Caddy:  ssh ... 'cd ~/cekdulu && $COMPOSE logs --tail 50 caddy'
TEKS
    exit 0
  fi
  sleep 10
done
galat "/healthz tidak menjawab lewat HTTPS dalam 5 menit. Cek: $COMPOSE logs caddy app (ACME butuh port 80 terbuka dan DNS $FQDN mengarah ke IP VM)."
