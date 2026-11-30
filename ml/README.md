# ml: pipeline data dan model

Pipeline latih/evaluasi klasifikasi pesan (normal, penipuan, promo). Rancangan: `docs/rancangan/CekDulu_Senpro.md` §4.
Jalankan dari akar repo, di virtualenv Python 3.12 atau container.

## Urutan kerja

1. Unduh dataset sendiri (setelah lisensi dikonfirmasi, lihat `data/LISENSI.md`). `data/unduh.py` hanya
   skrip bantu; URL diberikan lewat argumen dan skrip ini tidak dijalankan otomatis. Perlindungannya:
   hanya http/https (juga pada redirect), batas 50 MB (berkas `.part` dihapus bila terlewati atau gagal),
   dan SHA-256 hasil dicetak.
2. Tulis `ml/data/konfigurasi.json` (atau pakai `--csv` untuk satu berkas). **Peta label tidak ditulis di
   kode** karena kode label dataset asli belum terverifikasi:

   ```json
   {
     "sumber": [
       {
         "path": "ml/data/raw/dataset.csv",
         "kolom_teks": "<nama kolom teks>",
         "kolom_label": "<nama kolom label>",
         "peta_label": {"<kode mentah>": "normal", "<kode mentah lain>": "penipuan"}
       }
     ]
   }
   ```

   Label mentah yang tidak ada di peta menghentikan proses dengan pesan yang jelas.
3. **Kunci test set sekali**, setelah data awal lengkap, termasuk `contoh_tambahan*.csv`:
   `python -m ml.train --konfigurasi ml/data/konfigurasi.json --buat-pembagian`
   Tanpa `--buat-pembagian` dan tanpa `pembagian.json`, `ml.train` berhenti dengan error. Berkas yang
   sudah ada tidak pernah ditimpa. Data yang baru ditambahkan setelah kunci masuk latih.
4. Latih ulang (memakai kunci yang ada): `python -m ml.train --konfigurasi ml/data/konfigurasi.json`
5. Evaluasi ulang: `python -m ml.evaluate --konfigurasi ml/data/konfigurasi.json [--min-f1 <ambang>]`

## Perilaku `ml.train`

| Opsi | Efek |
|---|---|
| `--buat-pembagian` | Bagi stratified (seed dan rasio dari `--seed`, `--rasio-uji`) dan tulis `pembagian.json`. Sekali saja. |
| `--perluas-uji` | Contoh baru (hash belum dikenal) dibagi stratified per kelas dengan seed dan rasio yang tersimpan; sebagian ditambahkan ke test set. Hanya menambah: contoh lama tidak pernah dipindah, `versi_kunci` naik 1. Model lama tidak lagi sebanding dengan test set baru; latih ulang. |
| `--tanpa-test` | Eksperimen: hanya CV, test set tidak dievaluasi, tidak ada model atau `metrics.json` yang ditulis, `pembagian.json` tidak diubah. Hasil CV dicetak sebagai JSON. Tidak bisa bersama `--perluas-uji`. |

Tanpa `--perluas-uji`, contoh baru masuk latih dan dicatat sebagai latih di `pembagian.json`, supaya
perluasan berikutnya tidak memindahkan contoh yang sudah pernah dipakai melatih model.

**Konflik label.** Jika baris baru berteks sama dengan contoh di test set tetapi berlabel lain, baris
baru dibuang (contoh di test set menang), muncul peringatan, dan jumlahnya dicatat di
`konflik_dengan_uji_dibuang` pada `metrics.json`. Pelatihan tidak berhenti.

## Pencegahan kebocoran data

- Urutan: muat -> dedup (berdasarkan teks-praproses) -> bagi stratified -> kunci test set -> baru
  perbandingan model. CV 5-fold hanya memakai data latih, dan TF-IDF dilatih ulang di setiap lipatan.
- `pembagian.json` memuat hash SHA-256 teks-praproses dan label contoh uji (tanpa teks), daftar hash
  contoh latih, `versi_kunci`, `versi_praproses`, seed, rasio, dan `jumlah_evaluasi_test`. File ini
  **di-commit**. Setiap perubahan lewat `perbarui_pembagian`, yang menolak perubahan selain
  penambahan.
- Jika ada contoh test set yang hilang dari data, pelatihan berhenti dengan error.
- **Versi praproses.** `VERSI_PRAPROSES` (di `app/ml/praproses.py`) harus dinaikkan setiap kali keluaran
  `praproses` berubah. Jika berbeda dari yang tersimpan di `pembagian.json` atau di bundle model, pesannya
  "versi praproses berubah" (bukan "data berubah"), karena hash test set dan fitur model tidak lagi sesuai.
- Untuk membagi ulang dengan sengaja (misalnya dataset berganti), hapus `pembagian.json` secara
  manual dan catat alasannya. Metrik lama tidak boleh dibandingkan dengan yang baru.
- **Penghitung evaluasi.** `jumlah_evaluasi_test` naik setiap kali test set dievaluasi lewat `ml.train`
  atau `ml.evaluate`, dan dicatat di `metrics.json`. Makin sering test set dilihat, makin kurang bermakna
  ia sebagai ukuran tak bias; pilih model dengan CV, bukan dengan test set.
- **Near-duplicate.** `metrics.json` memuat `near_duplikat_uji`: persentase contoh uji yang kosinus TF-IDF
  karakternya dengan contoh latih terdekat >= 0,9. Hanya laporan; pembagian tidak diubah. Angka tinggi
  berarti test set terlalu mirip data latih dan metrik terlalu optimistis.
- `metrics.json` dihasilkan apa adanya dari test set terkunci; satu kali evaluasi per pelatihan.
  Target metrik belum ditetapkan (rancangan §4 dan §13).

## Privasi vocabulary dan kalibrasi

- TF-IDF kata dan karakter memakai `min_df=2`: n-gram yang hanya muncul di satu pesan tidak masuk
  vocabulary model, sehingga potongan unik (nama, nomor yang lolos praproses) tidak tersimpan di
  `model.joblib`.
- Nuansa kalibrasi (sengaja tidak diubah): TF-IDF dilatih sekali pada seluruh data latih, baru
  `CalibratedClassifierCV` membagi data latih menjadi 5 lipatan. IDF dan kosakata jadi "melihat" lipatan
  kalibrasi (teksnya, tanpa label), tetapi tidak pernah melihat test set. Model akhir adalah ensemble 5
  estimator; penjelasan merata-ratakan koefisiennya.

## Berkas keluaran

- `ml/model/model.joblib`: bundle `versi`, `pipeline`, `algoritma`, `kelas`, `dilatih_pada`,
  `versi_praproses`, `versi_sklearn`, ditambah `hash_latih` dan `hash_test_set` untuk pemeriksaan
  kebocoran. Muat hanya berkas buatan sendiri (pickle). `muat_model` menolak `versi_praproses` yang
  berbeda dan memberi peringatan jika versi scikit-learn berbeda.
- `ml/model/metrics.json`: versi, tanggal, algoritma, kriteria pemilihan, seed (`seed`, `seed_pembagian`),
  `versi_kunci`, rasio uji target dan aktual, versi Python/scikit-learn/numpy, jumlah data, hasil CV,
  metrik test, near-duplicate, `jumlah_evaluasi_test`, hash.

## Kode di aplikasi

`app/ml/praproses.py` (praproses yang sama untuk latih dan inferensi; pencocok URL-nya diimpor dari
`app/services/fitur_url.py` sehingga satu sumber kebenaran dengan `ekstrak_url`) dan `app/ml/model.py`
(`muat_model`, `prediksi`, `jelaskan`).
