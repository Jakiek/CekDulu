#!/bin/sh
set -e
alembic upgrade head
# Artikel edukasi: upsert idempoten. Gagal mengisi tidak boleh menahan aplikasi menyala.
python -m app.tugas.isi_edukasi || echo "Peringatan: pengisian artikel edukasi gagal" >&2
# Registri versi model (ml/model/versi/*): upsert idempoten dengan ON CONFLICT, aman jika dua VM
# menyala bersamaan. Menjadikan versi terbaru aktif hanya jika belum ada yang aktif.
python -m app.tugas.daftarkan_model || echo "Peringatan: pendaftaran versi model gagal" >&2
# --proxy-headers: IP klien (rate limit laporan, login Admin) dibaca dari X-Forwarded-For, tetapi
# hanya dari alamat di FORWARDED_ALLOW_IPS. Bawaan lokal 127.0.0.1: tanpa env, tak ada proxy
# yang dipercaya, jadi header palsu dari klien diabaikan. Di produksi compose mengisinya dengan
# IP Caddy. Jangan diisi "*": semua peer lalu bisa memalsukan IP klien.
exec uvicorn app.main:app --host 0.0.0.0 --port 8000 \
    --proxy-headers --forwarded-allow-ips="${FORWARDED_ALLOW_IPS:-127.0.0.1}"
