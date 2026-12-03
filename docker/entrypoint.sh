#!/bin/sh
set -e
alembic upgrade head
# Artikel edukasi: upsert idempoten. Gagal mengisi tidak boleh menahan aplikasi menyala.
python -m app.tugas.isi_edukasi || echo "Peringatan: pengisian artikel edukasi gagal" >&2
# Registri versi model (ml/model/versi/*): upsert idempoten dengan ON CONFLICT, aman jika dua VM
# menyala bersamaan. Menjadikan versi terbaru aktif hanya jika belum ada yang aktif.
python -m app.tugas.daftarkan_model || echo "Peringatan: pendaftaran versi model gagal" >&2
exec uvicorn app.main:app --host 0.0.0.0 --port 8000
