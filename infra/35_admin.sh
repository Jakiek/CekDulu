#!/usr/bin/env bash
# Membuat akun Admin (atau mengganti password-nya) di VM tanpa SSH, lewat Azure Run Command.
# Pakai: infra/35_admin.sh [--username <nama>]
#
# Username dan password dibaca di laptop (`read -s`, dua kali). Password tidak pernah ada di argv,
# keluaran, atau riwayat shell. Ia ditulis ke berkas sementara 0600 (builtin printf, bukan argv),
# dikirim sebagai protected parameter base64 lewat `az rest --body @berkas`, lalu di VM diteruskan ke
# kontainer app lewat variabel lingkungan ADMIN_PASSWORD_BARU (`docker compose exec -e NAMA`, tanpa
# nilai di argv) yang dibaca app/tugas/buat_admin.py. Berkas dan run command dihapus saat selesai.
# Soal log Azure (Activity Log, instance view):
# (terverifikasi dengan uji canary 4 Des 2026, `docs/riset/run-command.md`).
#
# Prasyarat: `az login`, aplikasi sudah jalan (infra/30_deploy.sh).
set -euo pipefail
# shellcheck source=_umum.sh disable=SC1091
. "$(dirname "${BASH_SOURCE[0]}")/_umum.sh"

# Aturan username dan panjang password disalin dari app/services/admin.py (POLA_USERNAME dan
# PASSWORD_MIN, brief "minimal 12 karakter") supaya gagal cepat sebelum menghubungi Azure.
# Pemeriksaan sebenarnya tetap dilakukan app di VM.
POLA_USERNAME='^[a-z0-9][a-z0-9._-]{2,31}$'
PASSWORD_MIN=12

USERNAME=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    --username)
      [ "$#" -ge 2 ] || galat "--username butuh nilai."
      USERNAME="$2"
      shift 2
      ;;
    *)
      # Nilai argumen tidak diulang di pesan: bisa saja password yang salah diketik.
      galat "Argumen tidak dikenal. Pakai: infra/35_admin.sh [--username <nama>]. Password hanya lewat prompt."
      ;;
  esac
done

if [ -z "$USERNAME" ]; then
  printf 'Username Admin: ' >&2
  IFS= read -r USERNAME
fi
[[ "$USERNAME" =~ $POLA_USERNAME ]] \
  || galat "Username: huruf kecil/angka/titik/garis bawah/strip, 3-32 karakter, mulai huruf atau angka."

printf 'Password baru (minimal %s karakter; tidak tampil): ' "$PASSWORD_MIN" >&2
IFS= read -rs PASSWORD
printf '\n' >&2
printf 'Ulangi password: ' >&2
IFS= read -rs PASSWORD2
printf '\n' >&2
[ "$PASSWORD" = "$PASSWORD2" ] || galat "Kedua password tidak sama."
unset PASSWORD2
[ "${#PASSWORD}" -ge "$PASSWORD_MIN" ] || galat "Password minimal $PASSWORD_MIN karakter."

muat_parameter
wajib RESOURCE_GROUP LOKASI NAMA_PREFIKS
pilih_langganan
pastikan_rg_ada
rc_siapkan
rc_pastikan_vm

# Builtin printf + pengalihan: nilainya tidak lewat argv proses mana pun. Berkas ada di direktori 0700.
(umask 077 && printf '%s' "$PASSWORD" >"$RC_TMP/pw")
unset PASSWORD

# Skrip di VM (POSIX; lihat catatan di 30_deploy.sh). Teksnya tidak rahasia.
cat >"$RC_TMP/admin.sh" <<'REMOTE'
set -eu
(set -o pipefail) 2>/dev/null && set -o pipefail
u="${CD_USER:?}"; nama="${CD_ADMIN_USER:?}"
dir="${CD_DIR:-/home/$u/cekdulu}"   # CD_DIR hanya untuk test; skrip lokal tidak pernah mengirimnya
# Rahasia hanya hidup di variabel lingkungan skrip ini dan proses exec; tidak dicetak.
ADMIN_PASSWORD_BARU="$(printf '%s' "${CD_ADMIN_PW_B64:?}" | base64 -d)"
unset CD_ADMIN_PW_B64
[ -n "$ADMIN_PASSWORD_BARU" ] || { echo "GALAT: password kosong setelah dikirim." >&2; exit 1; }
export ADMIN_PASSWORD_BARU
[ -f "$dir/.env.produksi" ] || { echo "GALAT: $dir/.env.produksi tidak ada; jalankan infra/30_deploy.sh dulu." >&2; exit 1; }
# `-e ADMIN_PASSWORD_BARU` tanpa nilai: Docker mengambil dari lingkungan klien, jadi tidak ada di argv.
runuser -u "$u" -- env HOME="/home/$u" bash -c \
  'cd "$1" && docker compose --env-file .env.produksi -f deploy/compose.prod.yml exec -T -e ADMIN_PASSWORD_BARU app python -m app.tugas.buat_admin --username "$2"' \
  _ "$dir" "$nama"
echo CEKDULU_OK
REMOTE

rc_jalankan admin "$RC_TMP/admin.sh" "$RC_BATAS_ADMIN_DETIK" CEKDULU_OK \
  "publik:CD_USER=$USER_VM" "publik:CD_ADMIN_USER=$USERNAME" "rahasia64:CD_ADMIN_PW_B64=$RC_TMP/pw"
log "Selesai. Login di https://$FQDN/admin/masuk"
