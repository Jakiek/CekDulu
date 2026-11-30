# Lisensi dan asal data

Ringkasan dari `docs/riset/dataset.md` (akses sumber 1 Des 2026). Status: **sebagian terverifikasi**.
Folder ini tidak memuat berkas dataset. Repo hanya berisi skrip unduh dan catatan ini.

## Dataset rekomendasi

**Indonesian SMS Spam Dataset** (Rahmi dan Wibisono), 3 kelas: normal, penipuan, promo.

- Pemilik: Yudi Wibisono, dibuat oleh mahasiswanya, Ferdila Rahmi (UPI), dan diterbitkan dengan izinnya.
- Blog primer: https://yudiwbs.wordpress.com/2018/08/05/dataset-klasifikasi-bahasa-indonesia-sms-spam-klasifikasi-teks-dengan-scikit-learn
- Unduh: http://bit.ly/yw_sms_spam_indonesia (Google Drive; tautan bisa mati).
- Format: ZIP berisi CSV `dataset_sms_spam_v1.csv`, kolom `Teks` dan `label`.
- Ukuran: 1.143 pesan (blog primer). Per kelas 569 normal, 335 penipuan, 239 promo (sumber sekunder).

## Status lisensi

| Hal | Status |
|---|---|
| Blog primer | "dengan lisensi creative commons", versi tidak disebut |
| CC BY-SA 4.0 | Dari dua repo GitHub yang mengutip (sekunder). **[belum terverifikasi: teks lisensi di dalam ZIP, `penjelasan.txt`, belum dibaca]** |
| Kode label (0/1/2 atau teks) | **[belum terverifikasi]**; peta label tidak ditulis di kode, diberikan lewat konfigurasi |
| Jumlah per kelas | **[belum terverifikasi]**; hitung sendiri dari CSV |
| Duplikat dan data pribadi | **[belum terverifikasi]**; periksa sebelum data dipakai atau disimpan |

Dataset lain yang dipertimbangkan tetapi tidak dipakai: korpus agustinustheo (kode label berbeda,
kelas penipuan hanya 420), ManualSMSSpamDetectionDataset (tanpa lisensi, biner), data BINUS/IEEE
(tanpa tautan unduhan). Rincian di `docs/riset/dataset.md`.

## Kewajiban jika CC BY-SA 4.0 terkonfirmasi

1. Atribusi: nama pemilik (Rahmi dan Wibisono), tautan sumber, lisensi, dan tanda bahwa data diubah
   (dedup, pembagian latih/uji).
2. ShareAlike: hasil turunan, termasuk gabungan dengan contoh tambahan, dibagikan dengan lisensi
   yang sama.

Ini penafsiran ringkas atas ketentuan umum CC BY-SA, bukan nasihat hukum. **[belum terverifikasi:
perlu dikonfirmasi pemilik repo atau dosen.]**

## Keputusan saat ini

- **Unduh lewat skrip** (`ml/data/unduh.py`, URL diberikan lewat argumen) sampai pemilik membuka ZIP
  dan memastikan isi `penjelasan.txt`. Berkas CSV hasil unduhan di-ignore git (`ml/data/*.csv`,
  `ml/data/raw/`).
- Setelah lisensi pasti CC BY-SA 4.0, menyimpan salinan di repo boleh dengan atribusi dan lisensi
  yang sama.
- Test dan CI memakai data sintetis tulisan sendiri; tidak ada unduhan di test.

## Contoh tambahan (modus baru)

Contoh tambahan (APK undangan/kurir, lowongan kerja palsu, investasi, judi online, QRIS palsu)
ditulis ulang dari pola pada sumber resmi di `docs/riset/dataset.md` §4, bukan disalin dari chat
pribadi. Disimpan di **berkas terpisah** (`ml/data/contoh_tambahan*.csv`) agar lisensi kode repo dan
lisensi data tidak tercampur. Jika digabung dengan dataset CC BY-SA lalu diterbitkan, data gabungan
mengikuti CC BY-SA.

Tidak ada berkas contoh tambahan yang dibuat dalam tugas ini.
