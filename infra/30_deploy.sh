#!/usr/bin/env bash
# Langkah 3: deploy aplikasi ke VM lewat Azure Run Command (tanpa SSH, port 22 tetap tertutup).
# Akses mengikuti akun Azure (RBAC langganan lab), jadi bisa dijalankan dari jaringan mana pun.
#
# Satu run command (skrip berjalan sebagai root di VM) mengerjakan:
# 1. tunggu cloud-init selesai (Docker terpasang)
# 2. git clone / pull repo publik ke /home/deploy/cekdulu sebagai user deploy
# 3. tulis .env.produksi (izin 600, pemilik deploy; tidak pernah lewat git)
# 4. docker compose --env-file .env.produksi -f deploy/compose.prod.yml up -d --build, lalu ps
# Setelah itu laptop menunggu https://<nama DNS>/healthz.
#
# Rahasia: isi .env.produksi dikirim sebagai protected parameter (base64) lewat `az rest --body
# @berkas` (lihat rc_jalankan di _umum.sh); tidak ada di argv, `--scripts`, atau riwayat shell.
# Soal Activity Log dan instance view: (terverifikasi dengan uji canary 4 Des 2026, `docs/riset/run-command.md`).
# Run command dihapus setelah selesai.
#
# Prasyarat: `az login`, infra/20_vm.sh sudah jalan, dan .env.produksi di akar repo sudah diisi
# (salin dari .env.produksi.example). Aman dijalankan ulang untuk memperbarui versi.
set -euo pipefail
# shellcheck source=_umum.sh disable=SC1091
. "$(dirname "${BASH_SOURCE[0]}")/_umum.sh"

muat_parameter
wajib RESOURCE_GROUP LOKASI NAMA_PREFIKS REPO_URL REPO_BRANCH
[[ "$REPO_URL" =~ ^https://[A-Za-z0-9./_-]+$ ]] || galat "REPO_URL harus https:// tanpa karakter khusus."
[[ "$REPO_BRANCH" =~ ^[A-Za-z0-9][A-Za-z0-9._/-]*$ && "$REPO_BRANCH" != *..* ]] \
  || galat "REPO_BRANCH tak valid: harus diawali huruf/angka, hanya huruf/angka/._/-, dan tanpa '..'."

ENV_LOKAL="${ENV_PRODUKSI:-$DIR_INFRA/../.env.produksi}"
[ -f "$ENV_LOKAL" ] || galat "Berkas $ENV_LOKAL tidak ada. Salin dari .env.produksi.example dan isi."
UKURAN_ENV="$(wc -c <"$ENV_LOKAL" | tr -d '[:space:]')"
[ "$UKURAN_ENV" -le "$RC_BATAS_RAHASIA_BYTE" ] \
  || galat "$ENV_LOKAL berukuran $UKURAN_ENV byte (batas $RC_BATAS_RAHASIA_BYTE untuk dikirim sebagai parameter Run Command)."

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

pilih_langganan
pastikan_rg_ada
rc_siapkan
rc_pastikan_vm

# Skrip yang berjalan di VM (sebagai root). Teksnya tidak rahasia: parameter bernama datang sebagai
# variabel lingkungan CD_*; CD_ENV_B64 adalah protected parameter. Ditulis POSIX (bukan bash) karena
# agen Run Command bisa menjalankannya dengan /bin/sh (dash di Ubuntu); `bash -c` dipakai eksplisit
# di tempat yang butuh pipefail.
cat >"$RC_TMP/deploy.sh" <<'REMOTE'
set -eu
(set -o pipefail) 2>/dev/null && set -o pipefail
u="${CD_USER:?}"; url="${CD_REPO_URL:?}"; cabang="${CD_REPO_BRANCH:?}"
dir="${CD_DIR:-/home/$u/cekdulu}"   # CD_DIR hanya untuk test; skrip lokal tidak pernah mengirimnya
# Simpan rahasia sebagai variabel shell biasa (tidak diekspor) dan buang dari lingkungan, supaya
# tidak diwarisi git/docker yang dijalankan di bawah.
envb64="${CD_ENV_B64:?}"
unset CD_ENV_B64
sbg() { runuser -u "$u" -- env HOME="/home/$u" "$@"; }
compose() {
  sbg bash -o pipefail -c 'cd "$1" && shift && docker compose --env-file .env.produksi -f deploy/compose.prod.yml "$@"' _ "$dir" "$@"
}

echo "==> cloud-init"
st=0
cloud-init status --wait >/dev/null 2>&1 || st=$?
case "$st" in
  0) ;;
  2) echo "PERINGATAN: cloud-init selesai dengan status degraded (kode 2); lanjut jika Docker terpasang." ;;
  *) echo "GALAT: cloud-init gagal (kode $st). Baca /var/log/cloud-init-output.log di VM." >&2; exit 1 ;;
esac
docker --version
docker compose version

echo "==> kode ($url, cabang $cabang)"
if [ -d "$dir/.git" ]; then
  sbg git -C "$dir" fetch --prune origin "$cabang"
  sbg git -C "$dir" checkout "$cabang"
  sbg git -C "$dir" pull --ff-only origin "$cabang"
else
  sbg git clone --branch "$cabang" "$url" "$dir"
fi
sbg git -C "$dir" log -1 --format='commit %h %s'
# Cabang harus sudah memuat berkas deploy dan entrypoint baru (push dijalankan pemilik).
if ! test -f "$dir/deploy/compose.prod.yml" || ! grep -q -- --proxy-headers "$dir/docker/entrypoint.sh"; then
  echo "GALAT: cabang '$cabang' di $url belum memuat berkas deploy (deploy/compose.prod.yml dan --proxy-headers di docker/entrypoint.sh); push/merge dulu." >&2
  exit 1
fi

echo "==> .env.produksi (izin 600, pemilik $u)"
umask 077
tmp="$(mktemp "$dir/.env.produksi.XXXXXX")"
trap 'rm -f "$tmp"' EXIT
printf '%s' "$envb64" | base64 -d >"$tmp"
envb64=""
[ -s "$tmp" ] && grep -q '^DOMAIN=' "$tmp" || { echo "GALAT: .env.produksi kosong atau rusak setelah dikirim." >&2; exit 1; }
chown "$u:$u" "$tmp"
chmod 600 "$tmp"
mv -f "$tmp" "$dir/.env.produksi"
trap - EXIT

echo "==> docker compose up -d --build"
log="$(mktemp)"
trap 'rm -f "$log"' EXIT
if ! compose up -d --build >"$log" 2>&1; then
  tail -n 40 "$log" >&2
  echo "GALAT: docker compose up gagal." >&2
  exit 1
fi
tail -n 10 "$log"
compose ps
echo CEKDULU_OK
REMOTE

rc_jalankan deploy "$RC_TMP/deploy.sh" "$RC_BATAS_DEPLOY_DETIK" CEKDULU_OK \
  "publik:CD_USER=$USER_VM" "publik:CD_REPO_URL=$REPO_URL" "publik:CD_REPO_BRANCH=$REPO_BRANCH" \
  "rahasia64:CD_ENV_B64=$ENV_LOKAL"

log "Menunggu https://$FQDN/healthz (Caddy meminta sertifikat Let's Encrypt; bisa 1-2 menit)"
for _ in $(seq 1 30); do
  JAWABAN="$(curl -fsS --max-time 10 "https://$FQDN/healthz" 2>/dev/null || true)"
  if [ "$JAWABAN" = '{"status":"ok"}' ]; then
    log "OK: https://$FQDN/healthz menjawab. Aplikasi: https://$FQDN/"
    cat <<TEKS

Membuat akun Admin (password lewat prompt tersembunyi, tidak masuk riwayat shell atau argv):
  infra/35_admin.sh --username <nama>
Log dan debug VM: dari portal (VM > Operations > Run command > RunShellScript), atau untuk shell
interaktif: infra/15_ssh.sh buka, sambung dengan klien SSH, lalu infra/15_ssh.sh tutup.
TEKS
    exit 0
  fi
  sleep "$RC_JEDA_DETIK"
done
galat "/healthz tidak menjawab lewat HTTPS dalam 5 menit. Cek log Caddy/app dari portal (Run command) atau lewat infra/15_ssh.sh buka. (ACME butuh port 80 terbuka dan DNS $FQDN mengarah ke IP VM.)"
