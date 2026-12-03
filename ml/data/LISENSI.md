# Lisensi dan asal data

Ringkasan dari `docs/riset/dataset.md` (akses sumber 1 Des 2026). Status dataset utama: **terverifikasi dari berkas asli** (`penjelasan.txt` di dalam ZIP, dibaca 1 Des 2026).
Folder ini tidak memuat berkas dataset. Repo hanya berisi skrip unduh dan catatan ini.

## Dataset rekomendasi

**Indonesian SMS Spam Dataset** (Rahmi dan Wibisono), 3 kelas: normal, penipuan, promo.

- Pemilik: Yudi Wibisono, dibuat oleh mahasiswanya, Ferdila Rahmi (UPI), dan diterbitkan dengan izinnya.
- Blog primer: https://yudiwbs.wordpress.com/2018/08/05/dataset-klasifikasi-bahasa-indonesia-sms-spam-klasifikasi-teks-dengan-scikit-learn
- Unduh: http://bit.ly/yw_sms_spam_indonesia (dialihkan ke halaman Google Drive). Unduhan langsung:
  `https://drive.google.com/uc?export=download&id=1-stKadfTgJLtYsHWqXhGO3nTjKVFxm_Q`.
- ZIP yang diperiksa: 52.848 byte, SHA-256 `8f666e86de36fc840f53303414c45399099c17358b30b4531c46a434d31f1f18`,
  berisi `dataset_sms_spam_v1.csv` (130.038 byte) dan `penjelasan.txt` (514 byte).
- Format: ZIP berisi CSV `dataset_sms_spam_v1.csv`, kolom `Teks` dan `label`.
- Ukuran: 1.143 pesan. Per kelas 569 normal, 335 penipuan, 239 promo. Angka ini tercantum di
  `penjelasan.txt` dan cocok dengan hitungan orchestrator langsung dari CSV.
- Versi: 1.0 (Agt 2018), menurut `penjelasan.txt`.
- Sitasi yang diminta pemilik: Rahmi, F. dan Wibisono, Y. (2016). *Aplikasi SMS Spam Filtering pada
  Android menggunakan Naive Bayes*, naskah tidak diterbitkan.

## Status lisensi

| Hal | Status |
|---|---|
| Lisensi | **CC BY-SA 4.0** (https://creativecommons.org/licenses/by-sa/4.0/), tertulis di `penjelasan.txt` |
| Kode label | `0` = normal, `1` = penipuan, `2` = promo (`penjelasan.txt`); dipetakan di `ml/data/konfigurasi.json` |
| Jumlah per kelas | 569 / 335 / 239, total 1.143; cocok dengan CSV |
| Duplikat | 1 baris duplikat persis (dibuang oleh dedup pipeline) |
| Data pribadi | Nama sudah diganti "nama1" oleh pemilik. Ada 151 baris yang memuat pola nomor HP (kemungkinan nomor pengirim promo/penipuan); `praproses` mengubahnya menjadi `phonetoken` sebelum masuk model, dan `min_df=2` membatasi kosakata langka |

Dataset lain yang dipertimbangkan tetapi tidak dipakai: korpus agustinustheo (kode label berbeda,
kelas penipuan hanya 420), ManualSMSSpamDetectionDataset (tanpa lisensi, biner), data BINUS/IEEE
(tanpa tautan unduhan). Rincian di `docs/riset/dataset.md`.

## Kewajiban CC BY-SA 4.0

1. Atribusi: nama pemilik (Rahmi dan Wibisono), tautan sumber, lisensi, dan tanda bahwa data diubah
   (dedup, pembagian latih/uji).
2. ShareAlike: hasil turunan, termasuk gabungan dengan contoh tambahan, dibagikan dengan lisensi
   yang sama.

Ini penafsiran ringkas atas ketentuan umum CC BY-SA, bukan nasihat hukum. **[belum terverifikasi:
perlu dikonfirmasi pemilik repo atau dosen.]**

## Keputusan saat ini

- Berkas dataset **tidak di-commit**. CSV ada di `ml/data/raw/` (di-ignore git) dan diunduh ulang dengan
  `ml/data/unduh.py` + tautan di atas; periksa SHA-256 ZIP-nya. Alasannya: repo publik, dan dataset
  memuat nomor HP walaupun nama sudah disamarkan. Lisensi sebenarnya mengizinkan penyimpanan dengan atribusi.
- Test dan CI memakai data sintetis tulisan sendiri; tidak ada unduhan di test.
- Test set utama **dikunci 2 Des 2026** dari dataset asli saja (keputusan pemilik). Contoh tambahan masuk
  latih; modus baru diukur dengan `uji_modus_baru.csv` yang dilaporkan terpisah.

## Contoh tambahan (modus baru)

Contoh tambahan (APK undangan/kurir, lowongan kerja palsu, investasi, judi online, QRIS palsu)
ditulis ulang dari pola pada sumber resmi di `docs/riset/dataset.md` §4, bukan disalin dari chat
pribadi. Disimpan di **berkas terpisah** (`ml/data/contoh_tambahan*.csv`) agar lisensi kode repo dan
lisensi data tidak tercampur. Jika digabung dengan dataset CC BY-SA lalu diterbitkan, data gabungan
mengikuti CC BY-SA.

Berkas yang ada (3 Des 2026), keduanya ditulis sendiri dari sumber di `docs/riset/dataset.md` §4 (kolom `sumber` merujuk ID S1–S27):

- `contoh_tambahan.csv`: 200 contoh **latih** (130 penipuan modus baru, 70 pembanding sah: 40 normal, 30 promo).
- `uji_modus_baru.csv`: 70 contoh **set uji terpisah** (45 penipuan, 15 normal, 10 promo), ditulis oleh penulis lain tanpa melihat contoh latih. Tidak pernah dipakai melatih; dilaporkan terpisah di `metrics.json["uji_terpisah"]`.

Domain di dalamnya fiktif (`*.example.*` atau rekaan), nomor HP berpola `08xx-0000-xxxx`, nama samaran. Judi online dan investasi bodong diberi label `penipuan`.

## Artefak model

Artefak tiap versi model, `ml/model/versi/<versi>/model.joblib` dan `ml/model/versi/<versi>/metrics.json`,
di-commit ke repo. Model memuat kosakata TF-IDF
(kata dan n-gram karakter dengan `min_df=2`) yang berasal dari dataset CC BY-SA 4.0, jadi berkas model
diperlakukan sebagai **karya turunan** dan dibagikan dengan lisensi yang sama (CC BY-SA 4.0), dengan
atribusi: Rahmi, F. dan Wibisono, Y., Indonesian SMS Spam Dataset v1.0 (2018), diubah dengan
dedup, praproses, dan pelatihan. `ml/data/pembagian.json` hanya berisi hash SHA-256, bukan teks.
