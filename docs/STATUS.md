# Status CekDulu

Diperbarui oleh orchestrator di akhir setiap tugas. Checklist tugas ada di §11 `docs/rancangan/CekDulu_Senpro.md`. File ini mencatat posisi kerja, keputusan, resource Azure yang menyala, dan hal yang menunggu pemilik.

## Posisi saat ini (30 Nov 2026, sesi pertama setelah handoff)

- **Fase aktif:** Fase 0, Persiapan.
- **Selesai di lokal (branch `543697`, belum di-push):**
  - repo git `main` + branch kerja `543697` (NIU disimpulkan dari nama berkas laporan pemilik; ganti nama branch jika salah);
  - kerangka FastAPI (`/` Halo, `/healthz`), pytest (2 test), ruff, `.github/workflows/ci.yml`, Dockerfile awal (non-root), docker-compose (app + postgres:17, port hanya di 127.0.0.1), README awal, LICENSE MIT, `docs/index.md` untuk Pages;
  - verifikasi orchestrator: ruff bersih, pytest 2 lulus (coverage 100%), `docker compose up` menampilkan "Halo" dan `/healthz` ok.
- **Python 3.12 di Mac:** lewat container `python:3.12-slim` (perintah di README). Belum ada virtualenv 3.12 lokal; opsi berikutnya `brew install uv` lalu `uv venv --python 3.12` jika pemilik mau.
- **Prioritas pemilik:** Junior Project (SiagaPanas, repo terpisah) dikerjakan lebih dulu. CekDulu berjalan sesuai arahan pemilik.

## Langkah berikutnya

1. Repo publik https://github.com/Jakiek/CekDulu sudah dibuat, dan `main` serta `543697` sudah di-push oleh pemilik (push selalu dijalankan pemilik). **CI pertama hijau** (run 46471997499: job `uji` dan `build` lulus). Peringatan: `actions/checkout@v4` dan `setup-python@v5` masih memakai Node.js 20 yang sudah usang, jadi naikkan versinya di tugas CI berikutnya.
2. Aktifkan GitHub Pages (`main` `/docs`) dan GitHub Project (Team Backlog); jadikan tugas §11 sebagai issue.
3. Budget alert Azure **sebelum** resource lain apa pun (butuh `az login` ulang, langganan, dan nominal dari pemilik).
4. Fase 1 dimulai dengan riset dataset (`peneliti`: lisensi dan jumlah per kelas).

## Menunggu pemilik

- **`az login` ulang.** Token Azure CLI kedaluwarsa (tidak aktif >12 jam). Langganan yang terbaca: `DTETI-LabIT` (langganan departemen).
- Konfirmasi NIU `543697` untuk nama branch.
- PR `543697` → `main` (menunggu persetujuan pemilik). Pages dari `/docs` juga akan menerbitkan `docs/STATUS.md` dan `docs/rancangan/`; putuskan apakah itu boleh publik.
- Langganan Azure untuk pengembangan: `DTETI-LabIT` atau Azure for Students pribadi, beserta region dan resource group yang boleh dipakai.
- Batas anggaran untuk budget alert (dan apakah akunmu berhak membuat budget di langganan departemen).
- Konfirmasi departemen soal layanan Azure yang tersedia dan deploy akhir di akun departemen.
- Nama pemegang hak cipta di `LICENSE` (sementara `Jakiek`).

## Resource Azure aktif

(belum ada)

## Keputusan yang sudah diambil

- **Senpro = CekDulu**, pemeriksa pesan, tautan, dan QR penipuan. Temanya keamanan digital, berbeda dari Junpro (iklim), sesuai syarat orisinalitas.
- **Rancangan v2** hanya mencakup proyek akhir. Tugas lab kelompok ada di Lampiran A.
- **Tiga tambahan v2** pilihan pemilik:
  - P9: cek gambar QR (OpenCV; URL → analisis tautan, QRIS → nama merchant + cek CRC);
  - deteksi APK di ujung rantai redirect (hanya header, file tidak diunduh);
  - P10: Bagikan ke keluarga (token acak yang di-hash, berlaku 7 hari, disimpan di PostgreSQL karena ada 2 VM di belakang LB).
- **Di luar lingkup:** aplikasi mobile, integrasi WhatsApp, IndoBERT/deep learning, penjelasan via LLM, AKS, login pengguna umum. OCR, bot Telegram, dan analisis isi APK dicatat sebagai pengembangan berikutnya.
- **Stack:** Python 3.12, FastAPI + Jinja2 + HTMX, scikit-learn (TF-IDF + LR/SVM/NB), PostgreSQL di container, Azure VNet 3 subnet + NSG + LB Standard + jump host, Azure Function + Cosmos DB free tier, image di GHCR, GitHub Actions.
- **Pelajaran dari Centsible:**
  - deploy ke Azure sejak Fase 4, bukan di minggu terakhir;
  - issue ditutup hanya dengan bukti;
  - tidak menjanjikan dataset atau uji coba yang tidak dijalankan.

## Placeholder

Daftar lengkap ada di §13 rancangan. Yang sudah terjawab dicatat di sini beserta file di `docs/riset/`:
- (belum ada)
