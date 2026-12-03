# Riset: kelayakan deploy FastAPI CekDulu ke Vercel (rencana cadangan)

Tanggal akses semua sumber: 4 Des 2026. Semua sumber adalah dokumentasi resmi (vercel.com, neon.com).
Status keseluruhan: terverifikasi untuk butir 1-4, 5 (sebagian), 6-9 (lihat catatan per butir).

## Ringkasan jawaban

| No | Pertanyaan | Jawaban | Status |
|---|---|---|---|
| 1 | Versi Python, deteksi, konfigurasi | 3.12 (default), 3.13, 3.14; `app.py`/`main.py`/dll. atau `tool.vercel.entrypoint`; `pyproject.toml`/`requirements.txt`/`uv.lock` + `vercel.json` opsional | terverifikasi |
| 2 | Batas bundle | 500 MB unzipped untuk Python; `excludeFiles` ada | terverifikasi |
| 3 | Lifespan | Didukung; shutdown maksimal 500 ms | terverifikasi |
| 4 | Durasi & memori (Hobby) | 300 dtk default dan maksimum; 2 GB / 1 vCPU | terverifikasi |
| 5 | Sistem berkas, multiprocessing | read-only + `/tmp` 500 MB; multiprocessing: tidak ditemukan | berkas terverifikasi; multiprocessing belum terverifikasi |
| 6 | Batas body request | 4,5 MB default | terverifikasi |
| 7 | Outbound & IP klien | Tanpa pembatasan default (tersirat); `x-forwarded-for` dan `x-real-ip` tersedia | terverifikasi (sebagian tersirat) |
| 8 | PostgreSQL | Neon via Marketplace; env `DATABASE_URL` dll. | terverifikasi; detail paket gratis lewat Vercel belum jelas |
| 9 | Hobby | "personal or non-commercial use" | terverifikasi |

## 1. Runtime Python, deteksi FastAPI, konfigurasi

Sumber: https://vercel.com/docs/functions/runtimes/python (diperbarui 2026-08-12), https://vercel.com/docs/functions/runtimes/python/python-version, https://vercel.com/docs/frameworks/backend/fastapi

- Versi Python: 3.12 (default), 3.13, 3.14. Kutipan: "**3.12** (default)", "**3.13**", "**3.14**". Jika tidak ditentukan atau tidak didukung, dipakai 3.12.
- Cara menetapkan versi: `requires-python` di `pyproject.toml`, berkas `.python-version`, atau `Pipfile.lock`. Contoh: `requires-python = ">=3.12"`.
- Deteksi framework: dari dependensi di `requirements.txt`, `pyproject.toml`, atau `Pipfile`. Kutipan: "detects your framework automatically when it finds a matching dependency".
- Entrypoint: `app.py`, `index.py`, `server.py`, `main.py`, `wsgi.py`, atau `asgi.py`, juga di dalam `src/` atau `app/`. Berkas harus mendefinisikan variabel tingkat atas `app` untuk FastAPI. Kutipan: "`app` for most ASGI or WSGI frameworks, including FastAPI and Flask".
- Entrypoint kustom: `[tool.vercel] entrypoint = "backend.server:app"` di `pyproject.toml` (halaman FastAPI). Catatan: halaman runtime Python tidak menyebut `api/index.py` untuk app FastAPI baru; direktori `/api` hanya dirujuk sebagai pola lama ("Existing projects using `/api`", halaman terpisah https://vercel.com/docs/functions/runtimes/python/api-directory, tidak dibaca).
- Dependensi: `pyproject.toml` (dengan atau tanpa `uv.lock`), `requirements.txt`, atau `Pipfile` + `Pipfile.lock`. Kutipan: "`pyproject.toml` (with or without a `uv.lock`), `requirements.txt`".
- `vercel.json`: opsional; dipakai untuk `functions` (`maxDuration`, `excludeFiles`), kuncinya berupa berkas entrypoint yang terdeteksi.
- Build command opsional: `[tool.vercel.scripts] build = "..."` di `pyproject.toml`.

## 2. Batas ukuran bundle

Sumber: https://vercel.com/docs/functions/limitations (2026-08-24), https://vercel.com/docs/functions/runtimes/python

- Batas Python: 500 MB unzipped. Kutipan: "For Python functions, the maximum uncompressed size is **500 MB**." (fungsi non-Python: 250 MB).
- Large Functions (beta): hingga 5 GB, memerlukan Fluid compute dengan Active CPU. Halaman tidak menyatakan keterbatasan paket Hobby untuk fitur ini; belum diuji.
- Tidak ada tree-shaking untuk Python. Kutipan: "There is no automatic tree-shaking for Python."
- `excludeFiles` didukung di `vercel.json` kunci `functions`, glob relatif ke root proyek:
  `{"functions": {"app.py": {"excludeFiles": "{tests/**,fixtures/**,...}"}}}`.
  Kutipan: "configure `excludeFiles` in `vercel.json` under the `functions` key".
- Cara mengukur: set env `VERCEL_ANALYZE_BUILD_OUTPUT=1` lalu deploy ulang; log build memuat ukuran dan berkas terbesar.
- Perhatian: halaman-halaman ini tidak memberi ukuran paket scikit-learn/scipy/numpy/opencv-python-headless dsb. Apakah total dependensi + model + data muat dalam 500 MB tidak dapat dipastikan dari dokumentasi; harus diukur dengan build percobaan.

## 3. ASGI lifespan

Sumber: https://vercel.com/docs/frameworks/backend/fastapi (bagian "Startup and shutdown"), https://vercel.com/changelog/fastapi-lifespan-events-are-now-supported-on-vercel (9 Des 2025)

- Didukung. Kutipan changelog: "Vercel now supports lifespan events for FastAPI apps."
- Batas shutdown: "Cleanup logic during shutdown is limited to a maximum of **500ms**" setelah SIGTERM. Log saat shutdown tidak muncul di dashboard.
- Implikasi: startup berjalan per instance fungsi (instance baru memuat ulang model/pool); tidak ada proses tunggal yang hidup lama.

## 4. Durasi eksekusi dan memori

Sumber: https://vercel.com/docs/functions/limitations, https://vercel.com/docs/plans/hobby

- Hobby (Fluid compute): default 300 dtk dan maksimum 300 dtk. Kutipan: "Hobby: 300s default and maximum."
- Memori Hobby: 2 GB / 1 vCPU (default dan maksimum). Pro/Enterprise maksimum 4 GB / 2 vCPU.
- Batas lain: 1.024 file descriptor dibagi seluruh eksekusi bersamaan (termasuk runtime). Kutipan: "1,024 shared across concurrent executions".
- Kuota Hobby bulanan: Active CPU 4 jam, Provisioned Memory 360 GB-jam, 1.000.000 invokasi. Kutipan: "Active CPU | 4 CPU-hrs".
- Hobby: region default `iad1` (AS timur); multi-region hanya Pro/Enterprise. Bukan masalah fungsional tetapi memengaruhi latensi dari Indonesia.

## 5. Sistem berkas dan multiprocessing

Sumber: https://vercel.com/docs/functions/runtimes (2026-08-12)

- Kutipan: "Read-only filesystem with writable `/tmp` scratch space up to 500 MB".
- `/tmp` milik satu instance, tidak dibagi antar instance, hilang saat instance berhenti. Dokumen sendiri menyatakan SQLite tidak bisa menyimpan data permanen; gunakan DB terkelola.
- Berkas proyek yang ikut bundle bisa dibaca; direktori kerja = root proyek (halaman runtime Python: "The working directory is the base of your project").
- `multiprocessing` / `ProcessPoolExecutor`: **tidak ditemukan** di halaman yang dicek (runtime Python, runtimes, limitations, FastAPI, hasil pencarian situs vercel.com). Dokumen hanya menyatakan isolasi microVM dan 1.024 file descriptor. Tidak ada pernyataan resmi bahwa didukung atau dilarang. Perlu uji percobaan (catatan: `multiprocessing.Queue/Pool` memakai `/dev/shm`/semaphore yang tidak dibahas dokumentasi). Status: belum terverifikasi.

## 6. Batas ukuran body request

Sumber: https://vercel.com/docs/functions/limitations (bagian "Request body size")

- Default 4,5 MB. Kutipan: "accept request bodies up to **4.5 MB** by default".
- Beta 20 MiB (Node.js, Python, Bun) butuh Fluid compute, memori Performance 4 GB (hanya Pro/Enterprise), dan `VERCEL_SUPPORT_LARGE_REQUEST_BODY=1`. Tidak tersedia di Hobby.
- Lebih dari batas: 413 `FUNCTION_PAYLOAD_TOO_LARGE`. Unggahan gambar ~2 MiB aman di bawah 4,5 MB (catatan: multipart menambah overhead kecil).
- Batas respons: 4,5 MB kecuali respons streaming.

## 7. Koneksi keluar dan IP klien

Sumber: https://vercel.com/docs/vercel-firewall/egress-firewall, https://vercel.com/docs/headers/request-headers (diperbarui 2025-12-13)

- Outbound: tidak ditemukan pembatasan default pada halaman yang dicek. Halaman Egress Firewall (beta privat, berbayar) menyatakan fungsi tanpa perimeter "keep unrestricted outbound access", dan perimeter baru "routes to the public internet with no restrictions". Tidak ada halaman yang secara eksplisit menjamin HTTP/DNS/TLS bebas; ini kesimpulan tersirat. Tidak ada pembahasan port atau SMTP.
- IP keluar: berasal dari rentang dinamis bersama, bukan IP tetap (IP statis butuh fitur terpisah). Kutipan Egress Firewall: "shared, rotating Vercel IP addresses". Relevan bila server tujuan membatasi IP.
- IP klien: `x-forwarded-for` = "The public IP address of the client that made the request." `x-real-ip` = "identical to the `x-forwarded-for` header". Ada juga `x-vercel-forwarded-for`.
- Vercel menimpa `X-Forwarded-For` dan tidak meneruskan IP eksternal: "overwrite the `X-Forwarded-For` header and **do not forward external IPs**". Implikasi: header bisa dipercaya langsung (tidak dapat dipalsukan klien), berbeda dengan Caddy 1 VM.
- Header terkait: `x-forwarded-proto`, `x-forwarded-host`.

## 8. PostgreSQL terkelola

Sumber: https://vercel.com/docs/postgres (2026-01-13), https://neon.com/docs/guides/vercel-managed-integration, https://neon.com/docs/introduction/plans, https://vercel.com/marketplace/neon

- Vercel Postgres sudah dihentikan; proyek baru memakai integrasi Marketplace. Kutipan: "Vercel Postgres is no longer available." Penyedia: Neon, Prisma Postgres, Supabase, AWS Aurora Postgres.
- Akun terpisah: tidak wajib. Dokumentasi Neon: instalasi integrasi yang dikelola Vercel membuat akun dan proyek Neon bila belum ada; tagihan lewat Vercel ("billing handled entirely inside Vercel"). Ada juga opsi menautkan akun Neon yang sudah ada.
- Variabel env yang disuntikkan (dokumentasi Neon, integrasi dikelola Vercel): `DATABASE_URL` (lewat pooler), `DATABASE_URL_UNPOOLED` (langsung), `PGHOST`, `PGHOST_UNPOOLED`, `PGUSER`, `PGDATABASE`, `PGPASSWORD`, dan `POSTGRES_*` "legacy" untuk kompatibilitas template Vercel Postgres, `NEON_PROJECT_ID`. Variabel disimpan sebagai sensitive secara default. Nama `POSTGRES_URL` tidak disebut eksplisit (hanya pola `POSTGRES_*`); belum terverifikasi nama persisnya.
- Paket gratis Neon (dokumentasi Neon, bukan Vercel): 100 proyek, 1 GB/proyek (20 GB total akun), 100 CU-jam/bulan/proyek, scale to zero selalu aktif (idle 5 menit). Kutipan: "Scale to zero is always enabled".
- Belum jelas: apakah instalasi lewat Vercel mendapat paket Free yang sama. Halaman Marketplace menyebut "a generous Free Plan" dan "Plans starting at $0" tetapi tanpa angka; halaman Neon-Vercel menyatakan paket dipilih saat instalasi. Status: sebagian belum terverifikasi.
- Koneksi: Neon mewajibkan TLS; driver `psycopg`/`asyncpg` memakai `sslmode=require`. Dokumen yang dibaca tidak membahas kompatibilitas asyncpg dengan pooler (PgBouncer, prepared statements); tidak ditemukan.
- Cold start Neon (scale to zero) menambah latensi permintaan pertama; tidak dikuantifikasi dalam halaman yang dicek.

## 9. Ketentuan paket Hobby

Sumber: https://vercel.com/legal/terms (bagian Hobby plan), https://vercel.com/docs/plans/hobby (2026-11-12), https://vercel.com/docs/limits/fair-use-guidelines

- Syarat: penggunaan Hobby dibatasi untuk "personal or non-commercial use" (Terms of Service). Proyek kuliah non-komersial sesuai.
- Vercel dapat menonaktifkan/menghapus deployment Hobby "with or without notice" (parafrase hasil baca; teks persis perlu dicek langsung di halaman terms).
- Gratis. Melebihi kuota: harus menunggu 30 hari ("wait until 30 days have passed"), tidak ada tagihan otomatis.
- Batas lain Hobby: 100 deployment/hari, 200 proyek, log runtime 1 jam, 12 fungsi per deployment (tidak berlaku karena FastAPI = satu fungsi).
- Catatan: pembacaan Terms dilakukan lewat ringkasan alat; dokumen hukum perlu dibaca pemilik sebelum bergantung padanya.

## Hal yang tidak ditemukan / perlu uji percobaan

1. `multiprocessing`/`ProcessPoolExecutor` di runtime Python (halaman dicek: runtime Python, runtimes, limitations, FastAPI, pencarian vercel.com).
2. Ukuran gabungan dependensi ML + model terhadap batas 500 MB (butuh build percobaan dengan `VERCEL_ANALYZE_BUILD_OUTPUT=1`).
3. Nama persis `POSTGRES_URL` dan kuota Neon Free lewat Marketplace Vercel.
4. Jaminan eksplisit outbound HTTP/DNS/TLS tanpa batas; hanya tersirat.
5. Kompatibilitas asyncpg dengan pooler Neon.
6. Halaman `api-directory` dan `functions/configuring-functions` tidak dibaca.

## Daftar sumber

- https://vercel.com/docs/functions/runtimes/python
- https://vercel.com/docs/functions/runtimes/python/python-version
- https://vercel.com/docs/frameworks/backend/fastapi
- https://vercel.com/docs/functions/limitations
- https://vercel.com/docs/functions/runtimes
- https://vercel.com/docs/headers/request-headers
- https://vercel.com/docs/vercel-firewall/egress-firewall
- https://vercel.com/docs/postgres
- https://vercel.com/marketplace/neon
- https://vercel.com/docs/plans/hobby
- https://vercel.com/docs/limits/fair-use-guidelines
- https://vercel.com/legal/terms
- https://vercel.com/changelog/fastapi-lifespan-events-are-now-supported-on-vercel
- https://neon.com/docs/guides/vercel-managed-integration
- https://neon.com/docs/introduction/plans
