---
layout: default
title: Panduan Demo
---

# Panduan demo

Untuk presentasi Senior Project. Sumber: `docs/rancangan/CekDulu_Senpro.md` §12 (skenario, versi yang sudah diperbarui), `README.md`, `.env.example`, `docker-compose.yml`, `app/tugas/buat_admin.py`, dan [Progres](progres.md). [Kembali ke beranda](index.md).

Panduan ini **tidak memuat password atau kunci apa pun**. Nilai rahasia dibuat sendiri di mesin lokal dan tidak boleh di-commit.

## Status bahan demo

| Bahan | Status |
|---|---|
| Aplikasi lokal (docker-compose) | Siap |
| Aplikasi di Azure | **Siap.** <https://reguler-kelompok-27-cd.japanwest.cloudapp.azure.com> (deploy 4 Desember 2026, terverifikasi: HTTPS, port DB tertutup, tahan reboot) |
| Tautan demo APK (milik sendiri, hanya mengirim header) | **Siap setelah deploy dengan `DEMO_MODE=1`** (kode sudah ada, belum di-deploy): `https://reguler-kelompok-27-cd.japanwest.cloudapp.azure.com/demo/undangan` |
| QR cetak | Belum dicetak |
| Video cadangan | Belum direkam |
| Versi PDF panduan ini untuk HP | `presentasi/CekDulu_Panduan_Demo.pdf` (tidak di-commit) |
| Halaman Statistik | Ada di Azure (Fase 7): Azure Function + Cosmos DB serverless, agregasi tiap 10 menit; DoD terbukti 4 Des 2026 |

Catatan tautan demo APK: pelindung SSRF menolak alamat lokal, jadi aplikasi **tidak bisa** memeriksa server di `localhost` atau jaringan privat. Tautan demo harus berupa alamat publik, dan pelindung SSRF tidak punya pengecualian untuk tautan ini. Karena itu demo APK dijalankan di Azure: aplikasi memeriksa alamat publiknya sendiri.

- `https://reguler-kelompok-27-cd.japanwest.cloudapp.azure.com/demo/undangan` dialihkan (302) ke `/demo/undangan.apk`. Alamat kedua hanya mengirim header `Content-Type: application/vnd.android.package-archive` dan `Content-Disposition: attachment; filename="undangan.apk"` dengan isi kosong; tidak ada APK sungguhan, dan jangan pernah memakai APK sungguhan.
- Kedua alamat hanya aktif bila `DEMO_MODE=1` di `.env.produksi` (lihat [Panduan deploy](panduan-deploy.md)); tanpa itu hasilnya 404. Nyalakan menjelang demo, matikan sesudahnya.
- Demo berjalan lewat share screen Zoom, jadi QR diunggah dari berkas gambar, bukan difoto dengan kamera.

## Menjalankan di lokal

Prasyarat: Docker Desktop. Jalankan dari akar repo.

1. Siapkan konfigurasi:

   ```bash
   cp .env.example .env
   ```

   Lalu edit `.env`:
   - isi `POSTGRES_PASSWORD` dengan nilai lokal buatan sendiri;
   - isi `KUNCI_SESI_ADMIN` dengan nilai acak minimal 32 byte, misalnya hasil perintah ini:

     ```bash
     python3 -c "import secrets; print(secrets.token_urlsafe(48))"
     ```

     Tanpa `KUNCI_SESI_ADMIN` (kosong atau kurang dari 32 byte), semua halaman `/admin/*` mati (404).
   - jangan mengisi `COOKIE_SECURE` saat demo lewat `http://localhost`, karena browser tidak mengirim ulang cookie Secure lewat http.

2. Jalankan aplikasi dan database (migrasi, artikel edukasi, dan pendaftaran versi model berjalan otomatis saat container menyala):

   ```bash
   docker compose up -d --build app
   ```

3. Cek kesehatan: buka <http://localhost:8000/healthz>, lalu <http://localhost:8000>.

4. Buat akun Admin. Password ditanyakan secara interaktif (minimal 12 karakter) dan tidak pernah lewat argumen:

   ```bash
   docker compose exec app python -m app.tugas.buat_admin --username demo
   ```

   Masuk di <http://localhost:8000/admin/masuk>. Simpan password di pengelola password, bukan di repo atau slide.

5. Setelah demo selesai:

   ```bash
   docker compose down
   ```

   Lalu tutup Docker Desktop bila tidak dipakai. Data PostgreSQL tetap ada di volume `pgdata`.

Model yang aktif saat pertama kali menyala: versi dengan tanggal latih terbaru (`20261203-4fc3f148`) jika belum ada versi aktif di database.

## Bahan demo

### Contoh pesan

Semua pesan ditulis sendiri berdasarkan pola umum, **bukan** chat orang sungguhan. Nomor HP dan domain fiktif. Hasil yang tertulis di kolom "Yang diharapkan" adalah harapan dari rancangan; **coba semuanya di H-1** dan sesuaikan kalimat bila hasil model berbeda, jangan menjanjikan hasil yang belum dilihat.

Hasil di kolom terakhir adalah hasil sungguhan di aplikasi Azure pada 4 Desember 2026 (versi model `20261203-4fc3f148`).

| # | Pesan | Yang diharapkan | Hasil di Azure |
|---|---|---|---|
| A | `Selamat! Nomor Anda terpilih mendapat hadiah Rp50.000.000 dari program undian. Segera transfer biaya admin Rp500.000 ke rekening 1234567890 lalu hubungi 0812-0000-1111.` | Penipuan; kata pemicu seperti hadiah dan transfer | Bahaya, penipuan 98% |
| B | `Kepada Yth. keluarga, kami mengundang Anda ke pernikahan kami. Lihat undangan di https://reguler-kelompok-27-cd.japanwest.cloudapp.azure.com/demo/undangan (file undangan.apk)` | Bahaya; tautan dialihkan lalu berakhir di unduhan APK | Bahaya, penipuan 98%; APK terdeteksi lewat jaringan (dicoba di Azure 5 Des 2026, `DEMO_MODE=1`) |
| C | `Paket kamu tertahan. Pasang aplikasi kurir.apk dari link yang kami kirim untuk melihat foto paket.` | Bahaya lewat aturan teks: pesan yang menyebut file `.apk` minimal Bahaya, bahkan tanpa tautan | Bahaya, penipuan 87% |
| D | `Besok rapat kelompok jam 10 di perpustakaan ya. Jangan lupa bawa laptop.` | Normal / Aman | Aman, pesan biasa 97% |
| E | `Diskon 30% semua menu akhir pekan ini di kafe kami. Tunjukkan pesan ini ke kasir.` | Promo | Aman, promosi 96% |

| F | `Selamat! Anda memenangkan hadiah Rp50 juta dari Shopee. Klaim di http://shopee-hadiah.xyz/klaim sebelum 24 jam.` | Bahaya; tautan .xyz tanpa HTTPS diperiksa di jaringan | Bahaya, penipuan 95% |

**Jangan pakai sebagai contoh pesan aman:** `Cek info beasiswa di https://ugm.ac.id ya` keliru dinilai Bahaya (penipuan 76%). Ini contoh nyata keterbatasan model (7 dari 25 pesan sah keliru); pakai hanya bila ditanya soal keterbatasan.

Pesan B bergantung pada tautan demo APK, yang aktif hanya setelah deploy dengan `DEMO_MODE=1`. Jika tautan itu belum aktif atau tidak bisa dijangkau dari server, pakai pesan C untuk skenario APK.

### Gambar QR

Gambar QR dibuat sebelum demo (dan dicetak untuk diperagakan). Jalankan dari folder di luar repo (misalnya `~/Desktop`) supaya gambar tidak ikut ter-commit. Tidak ada yang perlu dipasang di Mac:

```bash
# QRIS dummy (CRC benar)
docker run --rm -v "$PWD":/out -w /out python:3.12-slim sh -c 'pip install -q "qrcode[pil]" && python -c "import qrcode; qrcode.make(\"00020101021126370014ID.CO.QRIS.WWW0115ID12345678901235204581253033605802ID5920Warung Contoh Fiktif6010Yogyakarta6304AFE1\").save(\"qr-qris.png\")"'

# QR tautan demo APK
docker run --rm -v "$PWD":/out -w /out python:3.12-slim sh -c 'pip install -q "qrcode[pil]" && python -c "import qrcode; qrcode.make(\"https://reguler-kelompok-27-cd.japanwest.cloudapp.azure.com/demo/undangan\").save(\"qr-apk.png\")"'
```

- `qr-qris.png`: QRIS **dummy** dengan CRC yang benar. Payload-nya:

  `00020101021126370014ID.CO.QRIS.WWW0115ID12345678901235204581253033605802ID5920Warung Contoh Fiktif6010Yogyakarta6304AFE1`

  Parser aplikasi (`app/services/qris.py`) sudah dicoba pada payload ini: merchant "Warung Contoh Fiktif", kota "Yogyakarta", CRC valid. Semua datanya fiktif.
- `qr-apk.png`: berisi `https://reguler-kelompok-27-cd.japanwest.cloudapp.azure.com/demo/undangan`. QR ini hanya bisa didemokan setelah aplikasi di-deploy dengan `DEMO_MODE=1`.

Foto QR cetak dari HP **belum pernah diuji** dengan foto nyata. Karena demo lewat share screen Zoom, QR diunggah dari berkas gambar (bukan difoto dengan kamera); QR cetak hanya pelengkap.

## Skenario (sekitar 8 sampai 10 menit)

Urutannya mengikuti rancangan §12, disesuaikan dengan fitur yang sudah ada.

1. **Pesan hadiah palsu.** Tempel pesan A di tab Pesan/Tautan, tekan "Cek sekarang". Tunjukkan urutan hasil: kartu putusan, apa yang sebaiknya dilakukan, alasan, kata yang memicu. Buka "Detail teknis tautan" bila ada tautan.
2. **Pesan dengan `.apk` menjadi Bahaya.** Tempel pesan B (tautan demo APK, bila sudah aktif) atau pesan C. Jelaskan dua lapis: aturan teks (menyebut `.apk` minimal Bahaya) dan deteksi di jaringan (HEAD/GET stream, hanya header, file tidak diunduh). Sebutkan keterbatasannya: server penipu bisa menyamarkan header (*cloaking*), jadi "tidak terdeteksi" tidak sama dengan aman.
3. **Cek QR.** Buka tab Gambar QR, unggah `qr-apk.png` dari berkas (bila tautan demo sudah aktif): tautan terbaca lalu masuk analisis yang sama. Lalu unggah `qr-qris.png`: nama merchant dan kota tampil dengan pesan agar pengguna mencocokkannya. Jelaskan bahwa aplikasi **tidak bisa memastikan merchant asli**, hanya menampilkan nama dan memeriksa CRC.
4. **Bagikan ke keluarga.** Tekan "Bagikan ke keluarga" di halaman hasil, lalu buka tautan `/h/<token>` di HP kedua atau tab baru. Tunjukkan bahwa teks pesan tidak ikut dibagikan. Jelaskan: token acak 128 bit, yang disimpan hash-nya, berlaku 7 hari, disimpan di PostgreSQL. Di Azure, tautan ini bisa dibuka dari HP lewat data seluler.
5. **Pesan normal.** Tempel pesan D, putusan Aman.
6. **Laporkan.** Dari hasil, tekan "Laporkan", tempel ulang pesan, pilih jenis, centang persetujuan. Tunjukkan teks yang tersimpan sudah disamarkan (nomor HP, angka).
7. **Moderasi.** Masuk di `/admin/masuk`, buka `/admin/moderasi`, setujui laporan dengan label akhir. Jelaskan bahwa laporan yang disetujui masuk `data_latih_tambahan` untuk melatih versi berikutnya.
8. **Ganti versi model.** Buka `/admin/model`. Tunjukkan dua versi dan perbandingannya (F1 macro 0,935 dan 0,922 pada test set yang sama, penipuan tertangkap 62 dari 67 di keduanya). Aktifkan versi pertama, lalu buka Tentang Model: versi berganti dalam sekitar 15 detik tanpa restart. Mengaktifkan versi yang lebih buruk butuh centang konfirmasi. **Kembalikan versi aktif ke `20261203-4fc3f148` sebelum selesai.**
9. **Tentang Model.** Tunjukkan metrik, confusion matrix, hasil set modus baru (recall penipuan 0,956; model pertama 0,356), dan keterbatasannya: 7 dari 25 pesan sah keliru dianggap penipuan.
10. **Azure.** Buka portal Azure (filter tag `proyek=cekdulu`): VNet `10.20.0.0/16`, subnet `snet-app` `10.20.1.0/24`, NSG (hanya 80/443 terbuka; 22 tertutup). Tunjukkan port 5432 dan 22 tidak terjangkau dari luar (`nc -vz -w 5 20.78.174.194 5432` dan `... 22` → timeout), lalu VM → Operations → Run command sebagai cara deploy tanpa SSH. Function App dan Cosmos DB ada di daftar yang sama. Tunjukkan juga tombol tema terang/gelap di header. Jelaskan rencana multi-VM dan kenapa kodenya sudah siap (state di PostgreSQL, advisory lock).

11. **Statistik.** Buka `/statistik`: pemeriksaan per minggu, per tingkat, domain berisiko, dan jumlah APK. Jelaskan alurnya: setiap cek mengirim satu event ringkas (tanpa teks pesan, URL lengkap, atau IP) ke Azure Function, disimpan di Cosmos DB, lalu diagregasi tiap 10 menit. Jadi cek yang barusan belum tentu langsung muncul. Kalau Function atau Cosmos mati, pemeriksaan tetap jalan dan halaman ini menampilkan pesan ramah.

## Rencana cadangan

| Masalah | Cadangan | Status |
|---|---|---|
| Perlu mengurus VM saat demo | Tidak butuh SSH: `bash infra/30_deploy.sh` atau portal Azure → VM → Run command. Untuk debug interaktif: `bash infra/15_ssh.sh buka`, lalu `tutup` setelah selesai | Siap |
| Azure atau internet bermasalah | Jalankan docker-compose lokal di laptop (langkah di atas). Pemeriksaan tautan membutuhkan internet; tanpa internet, andalkan pesan C (aturan `.apk`) dan QRIS dummy | Siap |
| Demo langsung gagal | Putar video demo lengkap | **Belum direkam** |
| Layar tidak terbaca | Tampilkan screenshot setiap langkah | **Belum diambil** |
| QR dari HP tidak terbaca | Unggah gambar QR dari berkas | Siap setelah gambar dibuat |
| Admin tidak bisa masuk | Cek `KUNCI_SESI_ADMIN` terisi (minimal 32 byte) di `.env`, lalu `docker compose up -d --build app` lagi; buat ulang akun dengan perintah `buat_admin` | Siap |

## Persiapan H-1

- Jalankan seluruh skenario sekali dari awal sampai akhir dan catat hasil tiap pesan.
- Cek `/healthz` dan satu cek dari HP.
- Siapkan: pesan A, C, D, E, gambar QRIS dummy, QR APK (bila tautan demo sudah aktif), dan akun Admin.
- Buat video dan screenshot cadangan.
- Pastikan versi model aktif adalah `20261203-4fc3f148` (sudah dicek 4 Desember).
- Hasil pesan A, C, D, E, F dan QRIS dummy sudah dicoba di Azure pada 4 Desember (tabel di atas).
