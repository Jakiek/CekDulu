# Catatan belajar CekDulu (bahan kuis pemahaman 20%)

Setiap fase punya 3–5 hal yang harus bisa kamu jelaskan sendiri, beserta letaknya di kode, dan 2 pertanyaan penguji yang mungkin muncul. Bahasanya sengaja sederhana.

---

## Fase 0: Persiapan

**Yang harus bisa kamu jelaskan**

1. **Kenapa Docker sejak hari pertama.** Python di Mac-mu 3.14, sedangkan proyek memakai 3.12. Container `python:3.12-slim` menjamin versi yang sama di laptopmu, di CI, dan nanti di VM Azure. `docker compose up` menyalakan aplikasi dan PostgreSQL sekaligus (`docker-compose.yml`).
2. **Port hanya dibuka di 127.0.0.1.** Di `docker-compose.yml`, port ditulis `127.0.0.1:8000:8000` dan `127.0.0.1:5432:5432`. Artinya aplikasi dan database hanya bisa diakses dari laptopmu sendiri, tidak dari jaringan Wi-Fi yang sama. Ini konsep jaringan paling dasar: *bind address*.
3. **CI (Continuous Integration).** Setiap push menjalankan `.github/workflows/ci.yml`: lint (ruff), test (pytest + coverage), lalu build image Docker. Kalau ada yang merah, perubahan itu belum layak digabung. Postgres juga dinyalakan di CI sebagai *service container*, sehingga test database ikut berjalan (Centsible tidak melakukannya).
4. **`/healthz`.** Endpoint kecil yang menjawab `{"status": "ok"}`. Nanti load balancer Azure memanggilnya untuk tahu VM mana yang hidup (`app/routes/halaman.py`).

**Pertanyaan penguji yang mungkin muncul**

- "Kenapa tidak langsung install Python 3.12 di laptop saja?"
  → Bisa, tetapi container menjamin lingkungan yang identik di laptop, CI, dan server, dan tidak mengganggu Python bawaan.
- "Apa bedanya `docker compose down` dan `docker compose down -v`?"
  → `-v` ikut menghapus volume, sehingga data PostgreSQL hilang.

---

## Fase 2: Analisis tautan (bahan rubrik jaringan 20)

**Yang harus bisa kamu jelaskan**

1. **SSRF (Server-Side Request Forgery).** CekDulu membuka tautan dari pengguna. Penyerang bisa mengirim tautan ke alamat internal server, misalnya `http://169.254.169.254/` (metadata VM Azure yang bisa membocorkan token) atau `http://168.63.129.16/` (WireServer Azure). Pertahanannya ada di `app/services/jaringan_aman.py`:
   - nama domain di-*resolve* dulu ke IP;
   - **semua** IP harus publik, termasuk IPv4 yang disembunyikan di dalam alamat IPv6;
   - hanya port 80/443;
   - pengecekan diulang di setiap lompatan redirect.
2. **IP pinning dan DNS rebinding.** Penyerang bisa membuat domain yang menjawab IP publik saat dicek, lalu IP internal saat disambung. Karena itu kita menyambung ke **IP yang sudah dicek**, bukan me-*resolve* ulang. Nama asli tetap dikirim lewat header `Host` dan SNI agar sertifikat HTTPS tetap terverifikasi (`TransportAman`).
3. **Redirect manual, HEAD vs GET.** Kita mengikuti redirect sendiri (maks 5 lompatan) supaya setiap lompatan lolos pelindung (`app/services/rantai.py`). Di ujung rantai kita kirim `HEAD`, yang hanya meminta header. Jika server menolak (400/403/404/405/501), kita kirim `GET` dalam mode *stream* lalu menutup koneksi setelah header diterima, **tanpa membaca isinya**.
4. **Deteksi APK tanpa mengunduh.** File aplikasi Android dikenali dari header `Content-Type: application/vnd.android.package-archive`, dari nama file di `Content-Disposition`, atau dari akhiran `.apk` di path (`app/services/apk.py`). Keterbatasannya: server penipu bisa memalsukan header atau memberi jawaban berbeda ke bot (*cloaking*). Jadi "tidak terdeteksi" ≠ aman.
5. **Sinyal jaringan lain** (`app/services/info_jaringan.py`, `analisis_tautan.py`):
   - DNS (A/AAAA/CNAME/MX);
   - sertifikat TLS (penerbit, masa berlaku, cocok tidaknya nama);
   - umur domain lewat RDAP;
   - struktur URL: IP mentah, punycode, pemendek, TLD berisiko.

   Semua digabung menjadi skor dengan bobot heuristik di satu tempat (`BOBOT`). APK selalu menjadi "Bahaya".

**Pertanyaan penguji yang mungkin muncul**

- "Apa itu SSRF dan bagaimana kamu mencegahnya? Kenapa memblokir IP privat saja tidak cukup?"
  → Ada notasi IP aneh (desimal, oktal, IPv4 di dalam IPv6), DNS rebinding, redirect ke alamat internal, dan IP khusus Azure seperti 168.63.129.16 yang secara teknis "publik".
- "Bagaimana kamu tahu tautan mengunduh APK tanpa mengunduh filenya?"
  → Dari header HTTP; jelaskan HEAD vs GET stream dan keterbatasan cloaking.

> Catatan: Fase 1 (model) dan Fase 3 (halaman web) ditambahkan setelah keduanya diterima.
