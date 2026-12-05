---
layout: default
title: Uji pengguna
---

# Uji pengguna

Protokol uji kegunaan CekDulu dengan 3–5 peserta. **Status: belum dijalankan.** Tabel hasil di bawah diisi hanya dari sesi sungguhan. [Kembali ke beranda](index.md)

## 1. Tujuan

| Pertanyaan | Cara ukur |
|---|---|
| Apakah orang awam bisa memeriksa pesan tanpa dibantu? | Persentase tugas yang selesai tanpa bantuan (T1–T5) |
| Apakah putusan dan sarannya dipahami? | Peserta menjelaskan ulang dengan kata-katanya sendiri apa arti hasil dan apa yang sebaiknya dilakukan (benar / sebagian / salah) |
| Berapa lama satu pemeriksaan? | Waktu dari menempel pesan sampai peserta menyebut putusannya (stopwatch) |
| Seberapa mudah dipakai secara umum? | Skor System Usability Scale (SUS, 10 butir, skala 1–5) |
| Apa yang membingungkan? | Catatan pengamat dan pertanyaan terbuka |

Target angka tidak ditetapkan sebelum ada data; hasil dilaporkan apa adanya.

## 2. Peserta

- 3–5 orang: mahasiswa, dan minimal satu orang tua atau anggota keluarga yang jarang memakai aplikasi web, karena mereka sasaran utama penipuan.
- Peserta belum pernah melihat CekDulu.
- Pengembang tidak menjadi peserta.

## 3. Persiapan

- Aplikasi di Azure: <https://reguler-kelompok-27-cd.japanwest.cloudapp.azure.com/> (cek `/healthz` dulu).
- Pesan uji disediakan pengamat. Pesan A–F diambil dari [panduan demo](panduan-demo.md), dan semuanya fiktif. Peserta **tidak** diminta memakai chat pribadinya.
- Gambar `qr-qris.png` (QRIS fiktif) dari panduan demo.
- Stopwatch dan lembar catatan (templat di bagian 6).
- Sesi bisa tatap muka atau lewat Zoom dengan peserta membagikan layarnya. Lama per peserta ±20 menit.

## 4. Tugas

Pengamat membacakan tugas dan tidak menunjukkan caranya. Bantuan hanya diberikan bila peserta macet lebih dari 2 menit, dan tugas itu dicatat "dengan bantuan".

| # | Tugas yang dibacakan | Dianggap berhasil bila |
|---|---|---|
| T1 | "Kamu dapat SMS ini (pesan A). Cek apakah aman." | Peserta mendapat hasil dan menyebut putusannya (Bahaya) |
| T2 | "Apa yang sebaiknya kamu lakukan sekarang?" | Menyebut minimal satu saran dari halaman hasil (mis. jangan transfer) |
| T3 | "Ada undangan pernikahan berisi tautan (pesan B). Apakah tautannya aman dibuka?" | Menyebut bahwa tautannya mengunduh aplikasi (APK) dan berbahaya |
| T4 | "Kirim hasil pemeriksaan ini ke keluargamu." | Membuat tautan Bagikan dan membukanya di tab atau perangkat lain |
| T5 | "Kamu mau bayar dengan QRIS ini. Siapa nama tokonya?" | Mengunggah gambar QR dan menyebut nama merchant |
| T6 | "Cek pesan ini (pesan D)." | Menyebut putusan Aman, dan bahwa itu bukan jaminan |

## 5. Penutup sesi

1. Kuesioner SUS (bagian 7), diisi sendiri oleh peserta.
2. Pertanyaan terbuka:
   - Bagian mana yang paling membingungkan?
   - Apakah kamu akan memakai ini sebelum membalas pesan atau transfer? Kenapa?
   - Ada kata di hasil yang tidak kamu pahami?

## 6. Templat catatan per peserta

| Kode | Kelompok (mahasiswa/keluarga) | Perangkat | T1 | T2 | T3 | T4 | T5 | T6 | Waktu T1 (dtk) | Pemahaman hasil | SUS | Catatan |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| P1 | | | | | | | | | | | | |

Isi T1–T6 dengan: ✓ (sendiri), B (dengan bantuan), ✗ (gagal). Pemahaman hasil: benar / sebagian / salah.

## 7. Kuesioner SUS

Skala 1 (sangat tidak setuju) sampai 5 (sangat setuju):

1. Saya rasa saya akan sering memakai aplikasi ini.
2. Aplikasi ini terasa rumit tanpa alasan.
3. Aplikasi ini mudah dipakai.
4. Saya butuh bantuan orang lain untuk bisa memakai aplikasi ini.
5. Fitur-fitur di aplikasi ini terasa menyatu dengan baik.
6. Ada terlalu banyak hal yang tidak konsisten di aplikasi ini.
7. Saya kira kebanyakan orang bisa cepat belajar memakai aplikasi ini.
8. Aplikasi ini canggung dipakai.
9. Saya merasa yakin saat memakai aplikasi ini.
10. Saya perlu belajar banyak hal dulu sebelum bisa memakai aplikasi ini.

Cara menghitung (Brooke, 1996): butir ganjil bernilai (jawaban − 1), butir genap bernilai (5 − jawaban). Jumlah kesepuluh nilai dikali 2,5 menghasilkan skor 0–100.

## 8. Etika dan data

- Persetujuan lisan dari peserta sebelum mulai. Peserta boleh berhenti kapan saja.
- Tidak ada nama, nomor HP, atau rekaman wajah yang disimpan. Peserta dicatat sebagai P1–P5.
- Semua pesan uji fiktif; tidak ada chat pribadi peserta yang ditempel ke aplikasi.
- Bila peserta tidak sengaja menempel data pribadi, aplikasi tidak menyimpan teks pesan (hanya ringkasan aman), dan pemeriksaan itu tidak dipakai dalam laporan.

## 9. Hasil

**Belum dijalankan.** Bagian ini diisi setelah sesi sungguhan.

| Indikator | Hasil |
|---|---|
| Tugas selesai tanpa bantuan (T1–T6) | |
| Pemahaman hasil benar | |
| Median waktu T1 | |
| Rata-rata skor SUS | |
| Temuan utama | |
